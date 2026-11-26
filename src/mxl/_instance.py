# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""The MXL instance: one per process per domain; owns readers, writers and sync groups."""

from __future__ import annotations

import json
import os
import threading
import uuid
import weakref
from collections.abc import Iterable, Iterator, Sequence
from typing import Optional

from ._errors import ClosedError, InvalidArgument, MxlError, check
from ._flow import Reader, SyncGroup, Writer, _options_bytes
from ._mxl_cffi import ffi, lib

FLOW_DIR_SUFFIX = ".mxl-flow"


def is_tmpfs(path: str) -> bool:
    """True if `path` is on a RAM-backed filesystem (tmpfs/ramfs on Linux)."""
    b = ffi.new("bool*")
    check(lib.mxlIsTmpFs(os.fsencode(path), b), f"mxlIsTmpFs({path})")
    return bool(b[0])


class Instance:
    """Handle on an MXL domain (a directory, ideally on tmpfs, holding the flows).

    ``Instance()`` uses $MXL_DOMAIN. Use as a context manager, or call close();
    closing releases every reader/writer/sync group created from it.
    """

    def __init__(self, domain: Optional[str] = None, options=None):
        domain = domain or os.environ.get("MXL_DOMAIN")
        if not domain:
            raise ValueError("no domain given and MXL_DOMAIN is not set")
        self.domain = os.path.abspath(os.path.expanduser(os.fspath(domain)))
        if not os.path.isdir(self.domain):
            raise FileNotFoundError(f"MXL domain directory does not exist: {self.domain}")
        self._h = None
        self._lock = threading.RLock()
        self._children: weakref.WeakSet = weakref.WeakSet()
        h = lib.mxlCreateInstance(os.fsencode(self.domain), _options_bytes(options))
        if h == ffi.NULL:
            raise MxlError(lib.MXL_ERR_UNKNOWN, f"mxlCreateInstance({self.domain})")
        self._h = h

    # -- lifetime ------------------------------------------------------------------
    def _require_open(self):
        if self._h is None:
            raise ClosedError("Instance is closed")
        return self._h

    def _adopt(self, child):
        with self._lock:
            self._children.add(child)
        return child

    def _forget(self, child) -> None:
        with self._lock:
            self._children.discard(child)

    @property
    def closed(self) -> bool:
        return self._h is None

    def close(self) -> None:
        with self._lock:
            if self._h is None:
                return
            # sync groups first (they reference readers), then writers/readers
            children = sorted(list(self._children), key=lambda c: 0 if isinstance(c, SyncGroup) else 1)
            for c in children:
                try:
                    c.close()
                except Exception:
                    pass
            h, self._h = self._h, None
            lib.mxlDestroyInstance(h)

    def __enter__(self) -> Instance:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    # -- factories -----------------------------------------------------------------
    def reader(self, flow_id, options=None) -> Reader:
        """Open a passive reader on an existing flow."""
        with self._lock:
            return self._adopt(Reader(self, flow_id, options))

    def writer(self, flow_def, options=None) -> Writer:
        """Create (or reopen) a flow from its NMOS flow definition (dict or JSON string)
        and become its writer. options e.g. {"maxCommitBatchSizeHint": 1}."""
        with self._lock:
            return self._adopt(Writer(self, flow_def, options))

    def sync_group(self, readers: Sequence[Reader] = ()) -> SyncGroup:
        with self._lock:
            return self._adopt(SyncGroup(self, readers))

    # -- domain queries --------------------------------------------------------------
    def flow_def_json(self, flow_id) -> str:
        """Flow definition JSON text as stored in the domain."""
        h = self._require_open()
        fid = str(uuid.UUID(str(flow_id))).encode()
        size = ffi.new("size_t*", 0)
        for _ in range(5):  # the definition could change between the size query and the read
            st = lib.mxlGetFlowDef(h, fid, ffi.NULL, size)
            if size[0] == 0:
                check(st if st != lib.MXL_STATUS_OK else lib.MXL_ERR_UNKNOWN, f"flow_def({flow_id})")
            buf = ffi.new("char[]", size[0])
            st = lib.mxlGetFlowDef(h, fid, buf, size)
            if st == lib.MXL_STATUS_OK:
                return ffi.string(buf).decode()
            if st != lib.MXL_ERR_INVALID_ARG:
                check(st, f"flow_def({flow_id})")
        raise InvalidArgument(lib.MXL_ERR_INVALID_ARG, f"flow_def({flow_id}): size kept changing")

    def flow_def(self, flow_id) -> dict:
        """Flow definition as a dict."""
        return json.loads(self.flow_def_json(flow_id))

    def is_active(self, flow_id) -> bool:
        """True if a writer currently holds the flow."""
        b = ffi.new("bool*")
        check(lib.mxlIsFlowActive(self._require_open(), str(uuid.UUID(str(flow_id))).encode(), b),
              f"is_active({flow_id})")
        return bool(b[0])

    def flow_ids(self) -> list:
        """Ids of all flows present in the domain directory (active or not)."""
        out = []
        for name in os.listdir(self.domain):
            if name.endswith(FLOW_DIR_SUFFIX):
                try:
                    out.append(str(uuid.UUID(name[: -len(FLOW_DIR_SUFFIX)])))
                except ValueError:
                    pass
        return sorted(out)

    def flows(self) -> Iterator[tuple]:
        """(flow_id, flow_def dict) for every readable flow in the domain."""
        for fid in self.flow_ids():
            try:
                yield fid, self.flow_def(fid)
            except MxlError:
                continue

    def collect_garbage(self) -> None:
        """Delete flows in the domain that no reader/writer holds (e.g. after a crash)."""
        check(lib.mxlGarbageCollectFlows(self._require_open()), "mxlGarbageCollectFlows")

    @property
    def is_tmpfs(self) -> bool:
        return is_tmpfs(self.domain)

    def __repr__(self) -> str:
        return f"<Instance {self.domain}{' closed' if self._h is None else ''}>"


def open_readers(inst: Instance, flow_ids: Iterable) -> list:
    """Open readers on several flows; on failure close the ones already opened."""
    out: list = []
    try:
        for f in flow_ids:
            out.append(inst.reader(f))
    except BaseException:
        for r in out:
            r.close()
        raise
    return out
