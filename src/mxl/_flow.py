# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""Flow readers, writers, grains (discrete: video/data) and sample ranges (continuous: audio).

Memory model
------------
Grains and sample ranges are *zero-copy* views into the flow's shared-memory ring
buffer. They stay valid only until the writer laps that slot (``grain_count`` grains
later for discrete flows; half the ring for audio), and never after the owning
Reader/Writer is closed. Copy (``tobytes()``, ``to_array()``, ``np.copy``) anything
you need to keep longer. Accessing ``.data`` on a closed owner raises ClosedError,
but a memoryview/ndarray you already obtained cannot be revoked: do not use it
after closing.

Threading
---------
All blocking libmxl calls release the GIL. A single Reader or Writer must not be
used from several threads at once; open one handle per thread instead (libmxl
readers are cheap and passive).
"""

from __future__ import annotations

import contextlib
import enum
import json
import threading
import time
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Optional

from ._errors import (
    ClosedError,
    FlowInvalid,
    StaleGrain,
    TooEarly,
    TooLate,
    WriterStalled,
    check,
)
from ._mxl_cffi import ffi, lib
from ._time import UNDEFINED_INDEX, Rate

if TYPE_CHECKING:  # pragma: no cover
    import numpy as np

    from ._instance import Instance

GRAIN_FLAG_INVALID: int = lib.MXL_GRAIN_FLAG_INVALID


def _np():
    try:
        import numpy
    except ImportError as e:  # pragma: no cover
        raise ImportError("this feature needs numpy: pip install 'py-mxl[numpy]'") from e
    return numpy


class DataFormat(enum.IntEnum):
    UNSPECIFIED = lib.MXL_DATA_FORMAT_UNSPECIFIED
    VIDEO = lib.MXL_DATA_FORMAT_VIDEO
    AUDIO = lib.MXL_DATA_FORMAT_AUDIO
    DATA = lib.MXL_DATA_FORMAT_DATA
    #: Event queue flows (libmxl >= 1.2). Hard-coded so the value is known even when
    #: py-mxl is built against 1.1 headers; libmxl only ever appends to this enum.
    EVENT = 4


class PayloadLocation(enum.IntEnum):
    HOST_MEMORY = lib.MXL_PAYLOAD_LOCATION_HOST_MEMORY
    DEVICE_MEMORY = lib.MXL_PAYLOAD_LOCATION_DEVICE_MEMORY


def _fmt(v: int):
    try:
        return DataFormat(v)
    except ValueError:
        return v


# =============================================================================
# flow info
# =============================================================================
@dataclass(frozen=True)
class FlowConfig:
    """Immutable flow configuration (``mxlFlowConfigInfo``)."""

    id: uuid.UUID
    format: DataFormat
    rate: Rate
    flags: int
    max_commit_batch_size_hint: int
    max_sync_batch_size_hint: int
    payload_location: int
    device_index: int
    # discrete flows (video / data)
    slice_sizes: Optional[tuple] = None
    grain_count: Optional[int] = None
    # continuous flows (audio)
    channel_count: Optional[int] = None
    buffer_length: Optional[int] = None

    @classmethod
    def _from_c(cls, c) -> FlowConfig:
        fmt = _fmt(c.common.format)
        common = dict(
            id=uuid.UUID(bytes=bytes(c.common.id)),
            format=fmt,
            rate=Rate(c.common.grainRate.numerator, c.common.grainRate.denominator),
            flags=c.common.flags,
            max_commit_batch_size_hint=c.common.maxCommitBatchSizeHint,
            max_sync_batch_size_hint=c.common.maxSyncBatchSizeHint,
            payload_location=c.common.payloadLocation,
            device_index=c.common.deviceIndex,
        )
        if fmt == DataFormat.AUDIO:
            return cls(**common, channel_count=c.continuous.channelCount,
                       buffer_length=c.continuous.bufferLength)
        if fmt == DataFormat.EVENT:
            # Event flows have their own union member; py-mxl does not read or write them yet.
            return cls(**common)
        return cls(**common, slice_sizes=tuple(c.discrete.sliceSizes),
                   grain_count=c.discrete.grainCount)

    @property
    def is_discrete(self) -> bool:
        return self.format in (DataFormat.VIDEO, DataFormat.DATA)

    @property
    def is_continuous(self) -> bool:
        return self.format == DataFormat.AUDIO

    @property
    def is_event(self) -> bool:
        """True for libmxl >= 1.2 event queue flows (not readable through py-mxl yet)."""
        return self.format == DataFormat.EVENT

    @property
    def slice_size(self) -> int:
        """Bytes per slice of plane 0 (one line for video, 1 byte for data)."""
        if not self.slice_sizes:
            raise AttributeError("slice_size is only defined for discrete flows")
        return self.slice_sizes[0]

    line_size = slice_size  # video alias: stride of one v210 line


@dataclass(frozen=True)
class RuntimeInfo:
    """Snapshot of ``mxlFlowRuntimeInfo``.

    ``head_index`` is None before the first commit. libmxl initialises the head to 0 for
    a fresh flow, so index 0 (the TAI epoch, never used by a live writer) also maps to None.
    """

    head_index: Optional[int]
    last_write_time_ns: int
    last_read_time_ns: int

    @classmethod
    def _from_c(cls, c) -> RuntimeInfo:
        h = c.headIndex
        return cls(None if h in (UNDEFINED_INDEX, 0) else h, c.lastWriteTime, c.lastReadTime)


@dataclass(frozen=True)
class FlowInfo:
    config: FlowConfig
    runtime: RuntimeInfo


@dataclass(frozen=True)
class GrainInfo:
    """Plain snapshot of an ``mxlGrainInfo`` header."""

    index: int
    flags: int
    grain_size: int
    total_slices: int
    valid_slices: int

    @classmethod
    def _from_c(cls, gi) -> GrainInfo:
        return cls(gi.index, gi.flags, gi.grainSize, gi.totalSlices, gi.validSlices)


# =============================================================================
# common handle plumbing
# =============================================================================
class _Handle:
    _h: Any = None
    _inst: Instance

    def _require_open(self):
        if self._h is None:
            raise ClosedError(f"{type(self).__name__} is closed")
        if self._inst._h is None:
            raise ClosedError("Instance is closed")
        return self._h

    @property
    def closed(self) -> bool:
        return self._h is None

    def close(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


# =============================================================================
# discrete grains
# =============================================================================
class Grain:
    """A grain from a discrete (video/data) flow: header fields plus a zero-copy
    view of its payload in the ring buffer. Read-only for reader grains."""

    __slots__ = ("_owner", "_gi", "_ptr")
    writable = False

    def __init__(self, owner: _Handle, gi, ptr):
        self._owner, self._gi, self._ptr = owner, gi, ptr

    # header ---------------------------------------------------------------
    @property
    def index(self) -> int:
        return self._gi.index

    @property
    def size(self) -> int:
        """Full payload size in bytes (``grainSize``)."""
        return self._gi.grainSize

    @property
    def total_slices(self) -> int:
        return self._gi.totalSlices

    @property
    def valid_slices(self) -> int:
        return self._gi.validSlices

    @property
    def flags(self) -> int:
        return self._gi.flags

    @property
    def invalid(self) -> bool:
        """True if the writer flagged this grain MXL_GRAIN_FLAG_INVALID (e.g. lost input)."""
        return bool(self._gi.flags & GRAIN_FLAG_INVALID)

    @property
    def complete(self) -> bool:
        return self._gi.validSlices >= self._gi.totalSlices

    def info(self) -> GrainInfo:
        return GrainInfo._from_c(self._gi)

    # payload --------------------------------------------------------------
    @property
    def data(self) -> memoryview:
        """memoryview over the slot. No copy. Read-only for reader grains."""
        self._owner._require_open()
        mv = memoryview(ffi.buffer(self._ptr, self._gi.grainSize))
        return mv if self.writable else mv.toreadonly()

    def tobytes(self) -> bytes:
        """Copy of the payload, safe to keep after the slot is reused."""
        self._owner._require_open()
        return ffi.unpack(ffi.cast("char*", self._ptr), self._gi.grainSize)

    def array(self, dtype="u1", shape=None) -> np.ndarray:
        """numpy view over the slot (no copy). Read-only for reader grains."""
        np = _np()
        a = np.frombuffer(self.data, dtype=dtype)
        return a.reshape(shape) if shape is not None else a

    def __len__(self) -> int:
        return self._gi.grainSize

    def __repr__(self) -> str:
        return (f"<{type(self).__name__} index={self.index} size={self.size} "
                f"slices={self.valid_slices}/{self.total_slices}"
                f"{' INVALID' if self.invalid else ''}>")


class WritableGrain(Grain):
    """A grain opened by a Writer. Fill ``data`` then commit (the ``Writer.grain``
    context manager does this for you). Supports progressive (sliced) commits."""

    __slots__ = ("_done",)
    writable = True

    def __init__(self, owner: Writer, gi, ptr):
        super().__init__(owner, gi, ptr)
        self._done = False

    @Grain.flags.setter  # type: ignore[attr-defined]  # mypy can't see the inherited property
    def flags(self, v: int) -> None:
        self._gi.flags = int(v)

    @Grain.valid_slices.setter  # type: ignore[attr-defined]  # mypy can't see the inherited property
    def valid_slices(self, v: int) -> None:
        if not 0 <= v <= self._gi.totalSlices:
            raise ValueError(f"valid_slices must be in 0..{self._gi.totalSlices}")
        self._gi.validSlices = int(v)

    @Grain.invalid.setter  # type: ignore[attr-defined]  # mypy can't see the inherited property
    def invalid(self, v: bool) -> None:
        if v:
            self._gi.flags |= GRAIN_FLAG_INVALID
        else:
            self._gi.flags &= ~GRAIN_FLAG_INVALID

    @property
    def done(self) -> bool:
        """True once fully committed or cancelled."""
        return self._done

    def write(self, src, offset: int = 0) -> None:
        """Copy a bytes-like object into the payload at `offset` (C-speed memmove)."""
        self._check_active()
        mv = memoryview(src).cast("B")
        if offset < 0 or offset + mv.nbytes > self._gi.grainSize:
            raise ValueError(f"{mv.nbytes} bytes at offset {offset} overflow grain of {self._gi.grainSize}")
        ffi.memmove(ffi.cast("uint8_t*", self._ptr) + offset, mv, mv.nbytes)

    def copy_from(self, other: Grain, flags: bool = True) -> None:
        """Copy another grain's payload (and flags) into this one at C speed."""
        self._check_active()
        other._owner._require_open()
        ffi.memmove(self._ptr, other._ptr, min(self._gi.grainSize, other._gi.grainSize))
        if flags:
            self._gi.flags = other._gi.flags

    def fill(self, byte: int = 0) -> None:
        self._check_active()
        ffi.memmove(self._ptr, bytes([byte]) * self._gi.grainSize, self._gi.grainSize)

    def commit(self, valid_slices: Optional[int] = None) -> None:
        """Publish the grain. ``commit()`` completes it (all slices valid).
        ``commit(n)`` with n < total publishes the first n slices as a partial grain and
        keeps it open, so readers using ``min_valid_slices`` can start early; finish
        with a later ``commit()``."""
        self._check_active()
        self.valid_slices = self._gi.totalSlices if valid_slices is None else valid_slices
        w: Writer = self._owner  # type: ignore[assignment]
        check(lib.mxlFlowWriterCommitGrain(w._require_open(), self._gi), f"commit grain {self.index}")
        if self._gi.validSlices >= self._gi.totalSlices:
            self._done = True
            w._open = None

    def cancel(self) -> None:
        """Abandon the grain (nothing more is published)."""
        if self._done:
            return
        w: Writer = self._owner  # type: ignore[assignment]
        self._done = True
        w._open = None
        if w._h is not None and w._inst._h is not None:
            check(lib.mxlFlowWriterCancelGrain(w._h), f"cancel grain {self.index}")

    def _check_active(self):
        if self._done:
            raise RuntimeError(f"grain {self.index} is already committed/cancelled")
        self._owner._require_open()


# =============================================================================
# continuous samples
# =============================================================================
class Samples:
    """A range of audio samples across all channels: ``count`` samples ending at
    (exclusive) ``index``, i.e. sample indices ``[index - count, index)``.

    Each channel is a contiguous float32 region of the ring that may wrap, so it
    is exposed as up to two fragments. ``to_array()`` gives a (channels, count) copy.
    """

    __slots__ = ("_owner", "_s", "index", "count")
    writable = False

    def __init__(self, owner: _Handle, s, index: int, count: int):
        self._owner, self._s, self.index, self.count = owner, s, index, count

    @property
    def start_index(self) -> int:
        return self.index - self.count

    @property
    def channels(self) -> int:
        return self._s.count

    @property
    def word_size(self) -> int:
        n = self._s.base.fragments[0].size + self._s.base.fragments[1].size
        return n // self.count if self.count else 4

    def _frag_ptrs(self, ch: int):
        if not 0 <= ch < self._s.count:
            raise IndexError(f"channel {ch} out of range 0..{self._s.count - 1}")
        self._owner._require_open()
        off = ch * self._s.stride
        out = []
        for f in self._s.base.fragments:
            if f.size:
                out.append((ffi.cast("uint8_t*", f.pointer) + off, f.size))
        return out

    def fragments(self, ch: int) -> tuple:
        """Zero-copy memoryviews (1 or 2) covering channel `ch` in time order."""
        views = tuple(memoryview(ffi.buffer(p, n)) for p, n in self._frag_ptrs(ch))
        return views if self.writable else tuple(v.toreadonly() for v in views)

    def views(self, ch: int, dtype="<f4") -> tuple:
        """Zero-copy numpy arrays (1 or 2) for channel `ch` in time order."""
        np = _np()
        return tuple(np.frombuffer(v, dtype=dtype) for v in self.fragments(ch))

    def channel(self, ch: int, dtype="<f4") -> np.ndarray:
        """Copy of one channel as a contiguous 1-D array."""
        np = _np()
        v = self.views(ch, dtype)
        return v[0].copy() if len(v) == 1 else np.concatenate(v)

    def to_array(self, dtype="<f4") -> np.ndarray:
        """Copy of all channels as a (channels, count) array."""
        np = _np()
        out = np.empty((self.channels, self.count), dtype=dtype)
        for ch in range(self.channels):
            pos = 0
            for v in self.views(ch, dtype):
                out[ch, pos:pos + v.size] = v
                pos += v.size
        return out

    def __len__(self) -> int:
        return self.count

    def __repr__(self) -> str:
        return (f"<{type(self).__name__} [{self.start_index}, {self.index}) "
                f"count={self.count} channels={self.channels}>")


class WritableSamples(Samples):
    """A sample range opened by a Writer. Fill it then commit."""

    __slots__ = ("_done",)
    writable = True

    def __init__(self, owner: Writer, s, index: int, count: int):
        super().__init__(owner, s, index, count)
        self._done = False

    def write(self, data, dtype="<f4") -> None:
        """Copy `data` in: shape (channels, count), or (count,) to write every channel."""
        np = _np()
        self._check_active()
        a = np.asarray(data, dtype=dtype)
        if a.ndim == 1:
            a = np.broadcast_to(a, (self.channels, a.shape[0]))
        if a.shape != (self.channels, self.count):
            raise ValueError(f"expected shape ({self.channels}, {self.count}) or ({self.count},), got {a.shape}")
        for ch in range(self.channels):
            pos = 0
            for v in self.views(ch, dtype):
                v[:] = a[ch, pos:pos + v.size]
                pos += v.size

    def write_channel(self, ch: int, data, dtype="<f4") -> None:
        np = _np()
        self._check_active()
        a = np.asarray(data, dtype=dtype).reshape(-1)
        if a.size != self.count:
            raise ValueError(f"expected {self.count} samples, got {a.size}")
        pos = 0
        for v in self.views(ch, dtype):
            v[:] = a[pos:pos + v.size]
            pos += v.size

    def silence(self) -> None:
        self._check_active()
        for ch in range(self.channels):
            for p, n in self._frag_ptrs(ch):
                ffi.memmove(p, bytes(n), n)

    @property
    def done(self) -> bool:
        return self._done

    def commit(self) -> None:
        self._check_active()
        w: Writer = self._owner  # type: ignore[assignment]
        check(lib.mxlFlowWriterCommitSamples(w._require_open()), f"commit samples ..{self.index}")
        self._done = True
        w._open = None

    def cancel(self) -> None:
        if self._done:
            return
        w: Writer = self._owner  # type: ignore[assignment]
        self._done = True
        w._open = None
        if w._h is not None and w._inst._h is not None:
            check(lib.mxlFlowWriterCancelSamples(w._h), "cancel samples")

    def _check_active(self):
        if self._done:
            raise RuntimeError("sample range is already committed/cancelled")
        self._owner._require_open()


# =============================================================================
# reader
# =============================================================================
class Reader(_Handle):
    """Passive reader of one flow. Create with ``Instance.reader(flow_id)``."""

    def __init__(self, inst: Instance, flow_id, options=None):
        self._inst = inst
        self.flow_id = str(uuid.UUID(str(flow_id)))
        self._options = _options_bytes(options)
        self._lock = threading.Lock()
        self._h = None
        self._open_handle()
        self.stats = dict(ok=0, too_late=0, too_early=0, stale=0, reopened=0)

    def _open_handle(self) -> None:
        p = ffi.new("mxlFlowReader*")
        check(lib.mxlCreateFlowReader(self._inst._require_open(), self.flow_id.encode(), self._options, p),
              f"create reader {self.flow_id}")
        self._h = p[0]
        c = ffi.new("mxlFlowConfigInfo*")
        try:
            check(lib.mxlFlowReaderGetConfigInfo(self._h, c), "reader config")
        except BaseException:
            lib.mxlReleaseFlowReader(self._inst._h, self._h)
            self._h = None
            raise
        self.config = FlowConfig._from_c(c)

    def close(self) -> None:
        with self._lock:
            h, self._h = self._h, None
            if h is not None and self._inst._h is not None:
                lib.mxlReleaseFlowReader(self._inst._h, h)
        self._inst._forget(self)

    def reopen(self) -> None:
        """Release and recreate the reader handle (after FlowInvalid: writer recreated the flow)."""
        with self._lock:
            h, self._h = self._h, None
            if h is not None and self._inst._h is not None:
                lib.mxlReleaseFlowReader(self._inst._h, h)
            self._open_handle()
        self.stats["reopened"] += 1

    # -- info -----------------------------------------------------------------
    @property
    def rate(self) -> Rate:
        return self.config.rate

    @property
    def format(self) -> DataFormat:
        return self.config.format

    def info(self) -> FlowInfo:
        i = ffi.new("mxlFlowInfo*")
        check(lib.mxlFlowReaderGetInfo(self._require_open(), i), "reader info")
        return FlowInfo(FlowConfig._from_c(i.config), RuntimeInfo._from_c(i.runtime))

    def runtime(self) -> RuntimeInfo:
        rt = ffi.new("mxlFlowRuntimeInfo*")
        check(lib.mxlFlowReaderGetRuntimeInfo(self._require_open(), rt), "reader runtime info")
        return RuntimeInfo._from_c(rt)

    @property
    def head_index(self) -> Optional[int]:
        """Last committed grain index (discrete) / end of last committed samples
        (continuous), or None if nothing was ever written."""
        return self.runtime().head_index

    def may_be_overwritten(self, index: int, count: int = 0) -> bool:
        """True if the writer may already be reusing the memory that held grain `index`
        (discrete) or the sample range of `count` samples ending at `index` (continuous).
        Call after processing a zero-copy view to detect a torn read."""
        head = self.head_index
        if head is None:
            return False
        if self.config.is_discrete:
            # the writer opens head+1 next; that slot is index's once head+1 >= index+grain_count
            return head + 1 >= index + self.config.grain_count  # type: ignore[operator]
        return head - self.config.buffer_length // 2 > index - count  # type: ignore[operator]

    def _resync_index(self, how: str) -> int:
        if how == "head":
            h = self.head_index
            if h is not None:
                return h
        return self.rate.current_index()

    # -- discrete ---------------------------------------------------------------
    def _require_discrete(self):
        if not self.config.is_discrete:
            raise TypeError(f"flow {self.flow_id} is {self.format.name}: use samples() instead")

    def get(self, index: int, timeout_ns: Optional[int] = None,
            min_valid_slices: Optional[int] = None) -> Grain:
        """Grain at `index`, blocking up to `timeout_ns` (default 2 grain periods).

        min_valid_slices: return as soon as that many slices are committed (partial
        grain / low-latency video). None waits for the complete grain.

        Raises TooLate (incl. StaleGrain), TooEarly, FlowInvalid, ...
        """
        self._require_discrete()
        h = self._require_open()
        if timeout_ns is None:
            timeout_ns = 2 * self.rate.period_ns
        gi = ffi.new("mxlGrainInfo*")
        pp = ffi.new("uint8_t**")
        if min_valid_slices is None:
            st = lib.mxlFlowReaderGetGrain(h, index, int(timeout_ns), gi, pp)
        else:
            st = lib.mxlFlowReaderGetGrainSlice(h, index, int(min_valid_slices), int(timeout_ns), gi, pp)
        check(st, f"get grain {index}")
        if gi.index != index:
            raise StaleGrain(lib.MXL_ERR_OUT_OF_RANGE_TOO_LATE, f"stale slot: asked {index}, got {gi.index}")
        return Grain(self, gi, pp[0])

    def get_nowait(self, index: int, min_valid_slices: Optional[int] = None) -> Grain:
        """Non-blocking get(); raises TooEarly immediately if not yet written."""
        self._require_discrete()
        h = self._require_open()
        gi = ffi.new("mxlGrainInfo*")
        pp = ffi.new("uint8_t**")
        if min_valid_slices is None:
            st = lib.mxlFlowReaderGetGrainNonBlocking(h, index, gi, pp)
        else:
            st = lib.mxlFlowReaderGetGrainSliceNonBlocking(h, index, int(min_valid_slices), gi, pp)
        check(st, f"get grain {index}")
        if gi.index != index:
            raise StaleGrain(lib.MXL_ERR_OUT_OF_RANGE_TOO_LATE, f"stale slot: asked {index}, got {gi.index}")
        return Grain(self, gi, pp[0])

    def grains(self, start: Any = "head", *, timeout_ns: Optional[int] = None,
               stall_timeout: Optional[float] = 5.0, stop: Optional[threading.Event] = None,
               resync: str = "head", reopen_on_invalid: bool = True) -> Iterator[Grain]:
        """Yield consecutive grains, handling the error cases:

        * TOO_LATE / stale slot -> skip ahead (``resync``: "head" = latest committed
          grain, "now" = clock index) and continue.
        * TOO_EARLY -> keep waiting; raise WriterStalled after ``stall_timeout`` s
          without data (None = wait forever).
        * FLOW_INVALID (writer restarted) -> reopen the reader and resync.

        start: "head" (latest committed), "now" (clock index) or an int index.
        stop: optional threading.Event; the iterator returns when it is set.
        """
        self._require_discrete()
        idx = self._resync_index("head" if start == "head" else "now") if isinstance(start, str) else int(start)
        if timeout_ns is None:
            timeout_ns = min(4 * self.rate.period_ns, 200_000_000)
        waiting_since: Optional[float] = None
        while stop is None or not stop.is_set():
            try:
                g = self.get(idx, timeout_ns)
            except TooEarly:
                self.stats["too_early"] += 1
                waiting_since = waiting_since or time.monotonic()
                if stall_timeout is not None and time.monotonic() - waiting_since > stall_timeout:
                    raise WriterStalled(f"no grain {idx} on {self.flow_id} for {stall_timeout}s") from None
                continue
            except StaleGrain:
                self.stats["stale"] += 1
                idx = self._resync_index(resync)
                continue
            except TooLate:
                self.stats["too_late"] += 1
                idx = self._resync_index(resync)
                continue
            except FlowInvalid:
                if not reopen_on_invalid:
                    raise
                self.reopen()
                idx = self._resync_index(resync)
                continue
            waiting_since = None
            self.stats["ok"] += 1
            yield g
            idx += 1

    __iter__ = grains

    # -- continuous ------------------------------------------------------------------
    def _require_continuous(self):
        if not self.config.is_continuous:
            raise TypeError(f"flow {self.flow_id} is {self.format.name}: use get()/grains() instead")

    @property
    def max_read_samples(self) -> int:
        self._require_continuous()
        n = ffi.new("size_t*")
        check(lib.mxlFlowReaderGetMaxReadLengthSamples(self._require_open(), n), "max read length")
        return n[0]

    def samples(self, index: int, count: int, timeout_ns: Optional[int] = None) -> Samples:
        """`count` samples per channel ending at (exclusive) `index`, blocking up to
        `timeout_ns` (default: 2x the range duration, at least 10 ms)."""
        self._require_continuous()
        h = self._require_open()
        if timeout_ns is None:
            timeout_ns = max(2 * count * self.rate.period_ns, 10_000_000)
        s = ffi.new("mxlWrappedMultiBufferSlice*")
        check(lib.mxlFlowReaderGetSamples(h, int(index), int(count), int(timeout_ns), s),
              f"get samples [{index - count}, {index})")
        return Samples(self, s, int(index), int(count))

    def samples_nowait(self, index: int, count: int) -> Samples:
        self._require_continuous()
        s = ffi.new("mxlWrappedMultiBufferSlice*")
        check(lib.mxlFlowReaderGetSamplesNonBlocking(self._require_open(), int(index), int(count), s),
              f"get samples [{index - count}, {index})")
        return Samples(self, s, int(index), int(count))

    def sample_batches(self, batch: int, start: Any = "head", *, timeout_ns: Optional[int] = None,
                       stall_timeout: Optional[float] = 5.0, stop: Optional[threading.Event] = None,
                       resync: str = "head", reopen_on_invalid: bool = True) -> Iterator[Samples]:
        """Yield consecutive `batch`-sample ranges with the same recovery rules as grains().
        start: "head", "now" or an int end-index of the first batch."""
        self._require_continuous()
        if isinstance(start, str):
            idx = self._resync_index("head" if start == "head" else "now")
            if start == "head" and self.head_index is None:
                idx += batch
        else:
            idx = int(start)
        waiting_since: Optional[float] = None
        while stop is None or not stop.is_set():
            try:
                s = self.samples(idx, batch, timeout_ns)
            except TooEarly:
                self.stats["too_early"] += 1
                waiting_since = waiting_since or time.monotonic()
                if stall_timeout is not None and time.monotonic() - waiting_since > stall_timeout:
                    raise WriterStalled(f"no samples up to {idx} on {self.flow_id} for {stall_timeout}s") from None
                continue
            except TooLate:
                self.stats["too_late"] += 1
                idx = max(self._resync_index(resync), batch)
                continue
            except FlowInvalid:
                if not reopen_on_invalid:
                    raise
                self.reopen()
                idx = max(self._resync_index(resync), batch)
                continue
            waiting_since = None
            self.stats["ok"] += 1
            yield s
            idx += batch

    def __repr__(self) -> str:
        state = "closed" if self._h is None else f"{self.format.name} @ {self.rate}"
        return f"<Reader {self.flow_id} {state}>"


# =============================================================================
# writer
# =============================================================================
class Writer(_Handle):
    """The single writer of a flow. Create with ``Instance.writer(flow_def)``."""

    def __init__(self, inst: Instance, flow_def, options=None):
        self._inst = inst
        self._lock = threading.Lock()
        self._h = None
        self._open: Optional[Any] = None  # the currently open WritableGrain / WritableSamples
        text = flow_def if isinstance(flow_def, str) else json.dumps(flow_def)
        try:
            self.flow_id = str(uuid.UUID(json.loads(text)["id"]))
        except (KeyError, ValueError, TypeError) as e:
            raise ValueError(f"flow definition needs a valid 'id': {e}") from None
        p = ffi.new("mxlFlowWriter*")
        c = ffi.new("mxlFlowConfigInfo*")
        created = ffi.new("bool*")
        check(lib.mxlCreateFlowWriter(inst._require_open(), text.encode(), _options_bytes(options), p, c, created),
              f"create writer {self.flow_id}")
        self._h = p[0]
        self.config = FlowConfig._from_c(c)
        self.created = bool(created[0])

    def close(self) -> None:
        with self._lock:
            if self._open is not None:
                try:
                    self._open.cancel()
                except Exception:
                    pass
            h, self._h = self._h, None
            if h is not None and self._inst._h is not None:
                lib.mxlReleaseFlowWriter(self._inst._h, h)
        self._inst._forget(self)

    @property
    def rate(self) -> Rate:
        return self.config.rate

    @property
    def format(self) -> DataFormat:
        return self.config.format

    def _begin(self):
        h = self._require_open()
        if self._open is not None:
            raise RuntimeError(f"{self._open!r} is still open: commit or cancel it first")
        return h

    # -- discrete -------------------------------------------------------------------
    def _require_discrete(self):
        if not self.config.is_discrete:
            raise TypeError(f"flow {self.flow_id} is {self.format.name}: use samples() instead")

    def open_grain(self, index: int) -> WritableGrain:
        """Open the slot for `index`. You must commit() or cancel() it before opening another.
        valid_slices and flags are reset to 0; commit() with no args publishes the whole grain."""
        self._require_discrete()
        h = self._begin()
        gi = ffi.new("mxlGrainInfo*")
        pp = ffi.new("uint8_t**")
        check(lib.mxlFlowWriterOpenGrain(h, int(index), gi, pp), f"open grain {index}")
        gi.validSlices = 0
        gi.flags = 0
        g = WritableGrain(self, gi, pp[0])
        self._open = g
        return g

    @contextlib.contextmanager
    def grain(self, index: int) -> Iterator[WritableGrain]:
        """``with writer.grain(i) as g:`` - commits on clean exit (whole grain unless you
        committed progressively), cancels on exception."""
        g = self.open_grain(index)
        try:
            yield g
        except BaseException:
            g.cancel()
            raise
        if not g.done:
            g.commit(g.total_slices)

    def write_grain(self, index: int, data, *, invalid: bool = False) -> None:
        """Convenience: copy a bytes-like `data` into grain `index` and commit it."""
        with self.grain(index) as g:
            g.write(data)
            g.invalid = invalid

    def slot_info(self, index: int) -> GrainInfo:
        """Header currently stored in the ring slot that `index` maps to."""
        self._require_discrete()
        gi = ffi.new("mxlGrainInfo*")
        check(lib.mxlFlowWriterGetGrainInfo(self._require_open(), int(index), gi), f"grain info {index}")
        return GrainInfo._from_c(gi)

    # -- continuous -----------------------------------------------------------------
    def _require_continuous(self):
        if not self.config.is_continuous:
            raise TypeError(f"flow {self.flow_id} is {self.format.name}: use grain() instead")

    @property
    def max_write_samples(self) -> int:
        self._require_continuous()
        n = ffi.new("size_t*")
        check(lib.mxlFlowWriterGetMaxWriteLengthSamples(self._require_open(), n), "max write length")
        return n[0]

    def open_samples(self, index: int, count: int) -> WritableSamples:
        """Open `count` samples per channel ending at (exclusive) `index`. Ranges must move
        forward: each must start at or after the end of the previously committed one."""
        self._require_continuous()
        h = self._begin()
        s = ffi.new("mxlMutableWrappedMultiBufferSlice*")
        check(lib.mxlFlowWriterOpenSamples(h, int(index), int(count), s),
              f"open samples [{index - count}, {index})")
        ws = WritableSamples(self, s, int(index), int(count))
        self._open = ws
        return ws

    @contextlib.contextmanager
    def samples(self, index: int, count: int) -> Iterator[WritableSamples]:
        """``with writer.samples(end, n) as s: s.write(block)`` - commit on exit, cancel on error."""
        s = self.open_samples(index, count)
        try:
            yield s
        except BaseException:
            s.cancel()
            raise
        if not s.done:
            s.commit()

    def write_samples(self, index: int, data) -> None:
        """Convenience: write a (channels, count) array ending at `index` and commit."""
        np = _np()
        a = np.asarray(data, dtype="<f4")
        count = a.shape[-1]
        with self.samples(index, count) as s:
            s.write(a)

    def __repr__(self) -> str:
        state = "closed" if self._h is None else f"{self.format.name} @ {self.rate}"
        return f"<Writer {self.flow_id} {state}>"


# =============================================================================
# synchronization group
# =============================================================================
class SyncGroup(_Handle):
    """Wait until data at a given time is available on several flows at once."""

    def __init__(self, inst: Instance, readers: Sequence[Reader] = ()):
        self._inst = inst
        self._lock = threading.Lock()
        self._h = None
        p = ffi.new("mxlFlowSynchronizationGroup*")
        check(lib.mxlCreateFlowSynchronizationGroup(inst._require_open(), p), "create sync group")
        self._h = p[0]
        self._readers: list = []
        for r in readers:
            self.add(r)

    def close(self) -> None:
        with self._lock:
            h, self._h = self._h, None
            if h is not None and self._inst._h is not None:
                lib.mxlReleaseFlowSynchronizationGroup(self._inst._h, h)
            self._readers.clear()
        self._inst._forget(self)

    def add(self, reader: Reader, min_valid_slices: Optional[int] = None) -> None:
        h = self._require_open()
        if min_valid_slices is None:
            check(lib.mxlFlowSynchronizationGroupAddReader(h, reader._require_open()), "sync group add")
        else:
            check(lib.mxlFlowSynchronizationGroupAddPartialGrainReader(
                h, reader._require_open(), int(min_valid_slices)), "sync group add partial")
        self._readers.append(reader)  # keep alive while in the group

    def remove(self, reader: Reader) -> None:
        check(lib.mxlFlowSynchronizationGroupRemoveReader(self._require_open(), reader._require_open()),
              "sync group remove")
        self._readers.remove(reader)

    def wait(self, timestamp_ns: int, timeout_ns: int) -> None:
        """Block until every member flow has data covering MXL time `timestamp_ns`.
        Raises TooEarly/Timeout on timeout, TooLate if already overwritten."""
        check(lib.mxlFlowSynchronizationGroupWaitForDataAt(self._require_open(), int(timestamp_ns), int(timeout_ns)),
              f"sync wait {timestamp_ns}")

    def wait_for_index(self, index: int, rate: Rate, timeout_ns: int) -> None:
        self.wait(rate.index_to_ns(index), timeout_ns)


def _options_bytes(options) -> bytes:
    if options is None or options == "":
        return b""
    if isinstance(options, (bytes, bytearray)):
        return bytes(options)
    if isinstance(options, str):
        return options.encode()
    return json.dumps(options).encode()
