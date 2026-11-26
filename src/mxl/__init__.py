# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""py-mxl: Python bindings for the Media eXchange Layer (libmxl).

    import mxl

    with mxl.Instance("/dev/shm/mxl") as inst, inst.reader(flow_id) as rd:
        for g in rd.grains():
            print(g.index, g.size)

libmxl must be installed; see README.md for build-time discovery options.
"""

from __future__ import annotations

from typing import NamedTuple

try:
    from ._mxl_cffi import ffi, lib
except ImportError as e:  # pragma: no cover
    raise ImportError(
        "py-mxl's compiled extension (mxl._mxl_cffi) could not be loaded: "
        f"{e}\nRun `python -m mxl_doctor` to see what is wrong and how to fix it. Usually the "
        "fix is to rebuild against the installed libmxl: "
        "`pip install --force-reinstall --no-deps --no-cache-dir .` in your py-mxl checkout."
    ) from e

from . import flowdef
from ._errors import (
    ClosedError,
    Conflict,
    FlowInvalid,
    FlowNotFound,
    InvalidArgument,
    InvalidHandle,
    MxlError,
    PermissionDenied,
    StaleGrain,
    Status,
    Timeout,
    TooEarly,
    TooLate,
    WriterStalled,
    check,
)
from ._flow import (
    GRAIN_FLAG_INVALID,
    DataFormat,
    FlowConfig,
    FlowInfo,
    Grain,
    GrainInfo,
    PayloadLocation,
    Reader,
    RuntimeInfo,
    Samples,
    SyncGroup,
    WritableGrain,
    WritableSamples,
    Writer,
)
from ._instance import Instance, is_tmpfs, open_readers
from ._time import UNDEFINED_INDEX, Rate, now_ns, sleep_ns, sleep_until_ns
from ._version import __version__ as __version__


class VersionInfo(NamedTuple):
    major: int
    minor: int
    bugfix: int
    build: int
    full: str


def libmxl_version() -> VersionInfo:
    """Version of the libmxl shared library loaded at runtime."""
    v = ffi.new("mxlVersionType*")
    check(lib.mxlGetVersion(v), "mxlGetVersion")
    return VersionInfo(v.major, v.minor, v.bugfix, v.build, ffi.string(v.full).decode() if v.full else "")


def version() -> str:
    """libmxl version string (prototype-compatible alias of libmxl_version().full)."""
    return libmxl_version().full


def derive_flow_def(src_def: dict, new_id, label: str, group=None) -> dict:
    """Prototype-compatible alias of :func:`mxl.flowdef.derive`."""
    return flowdef.derive(src_def, label=label, flow_id=new_id, group=group)


#: libmxl header version this extension was compiled against.
HEADER_VERSION = (lib.MXL_VERSION_MAJOR, lib.MXL_VERSION_MINOR, lib.MXL_VERSION_PATCH)


def _check_abi() -> None:
    rt = libmxl_version()
    if rt.major != HEADER_VERSION[0]:
        raise ImportError(
            f"py-mxl was built against libmxl {'.'.join(map(str, HEADER_VERSION))} but loaded "
            f"libmxl {rt.full or rt[:3]}: major versions differ. Rebuild py-mxl."
        )


_check_abi()

__all__ = [
    "Instance", "Reader", "Writer", "SyncGroup",
    "Grain", "WritableGrain", "Samples", "WritableSamples",
    "FlowConfig", "FlowInfo", "RuntimeInfo", "GrainInfo", "DataFormat", "PayloadLocation",
    "Rate", "now_ns", "sleep_ns", "sleep_until_ns", "UNDEFINED_INDEX", "GRAIN_FLAG_INVALID",
    "is_tmpfs", "open_readers", "flowdef", "derive_flow_def", "version", "libmxl_version", "HEADER_VERSION", "VersionInfo",
    "MxlError", "Status", "FlowNotFound", "TooLate", "TooEarly", "StaleGrain", "Timeout",
    "InvalidArgument", "Conflict", "PermissionDenied", "FlowInvalid", "InvalidHandle",
    "WriterStalled", "ClosedError", "check", "ffi", "lib",
]
