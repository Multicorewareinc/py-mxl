# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""Exception hierarchy mapped from mxlStatus codes."""

from __future__ import annotations

import enum

from ._mxl_cffi import lib


class Status(enum.IntEnum):
    OK = lib.MXL_STATUS_OK
    UNKNOWN = lib.MXL_ERR_UNKNOWN
    FLOW_NOT_FOUND = lib.MXL_ERR_FLOW_NOT_FOUND
    TOO_LATE = lib.MXL_ERR_OUT_OF_RANGE_TOO_LATE
    TOO_EARLY = lib.MXL_ERR_OUT_OF_RANGE_TOO_EARLY
    INVALID_FLOW_READER = lib.MXL_ERR_INVALID_FLOW_READER
    INVALID_FLOW_WRITER = lib.MXL_ERR_INVALID_FLOW_WRITER
    TIMEOUT = lib.MXL_ERR_TIMEOUT
    INVALID_ARG = lib.MXL_ERR_INVALID_ARG
    CONFLICT = lib.MXL_ERR_CONFLICT
    PERMISSION_DENIED = lib.MXL_ERR_PERMISSION_DENIED
    FLOW_INVALID = lib.MXL_ERR_FLOW_INVALID


class MxlError(Exception):
    """Base class for every error raised by a libmxl call."""

    def __init__(self, status: int, what: str = ""):
        self.status = status
        try:
            self.status_name = Status(status).name
        except ValueError:
            self.status_name = f"status {status}"
        self.what = what
        super().__init__(f"{what}: {self.status_name}" if what else self.status_name)


class FlowNotFound(MxlError, LookupError):
    """No flow with that id exists in the domain."""


class TooLate(MxlError):
    """The requested grain/samples were already overwritten (reader fell behind)."""


class TooEarly(MxlError):
    """The requested grain/samples are not written yet (timed out waiting)."""


class Timeout(MxlError, TimeoutError):
    """A wait timed out."""


class InvalidArgument(MxlError, ValueError):
    """libmxl rejected an argument (bad JSON, bad index/count, wrong flow type...)."""


class Conflict(MxlError):
    """Conflicting state, e.g. a flow with the same id but a different definition."""


class PermissionDenied(MxlError, PermissionError):
    """Filesystem permissions prevent access to the domain or flow."""


class FlowInvalid(MxlError):
    """The flow was recreated under the reader (writer restarted). Reopen the reader."""


class InvalidHandle(MxlError):
    """The reader/writer handle is not valid for this operation."""


class StaleGrain(TooLate):
    """Blocking read returned OK but the slot holds a different index (the writer lapped it)."""


class WriterStalled(TimeoutError):
    """A stream iterator saw no new data for longer than its stall timeout."""


class ClosedError(RuntimeError):
    """Operation on a closed Instance / Reader / Writer / SyncGroup."""


_CLASSES = {
    Status.FLOW_NOT_FOUND: FlowNotFound,
    Status.TOO_LATE: TooLate,
    Status.TOO_EARLY: TooEarly,
    Status.TIMEOUT: Timeout,
    Status.INVALID_ARG: InvalidArgument,
    Status.CONFLICT: Conflict,
    Status.PERMISSION_DENIED: PermissionDenied,
    Status.FLOW_INVALID: FlowInvalid,
    Status.INVALID_FLOW_READER: InvalidHandle,
    Status.INVALID_FLOW_WRITER: InvalidHandle,
}


def error_for(status: int, what: str = "") -> MxlError:
    return _CLASSES.get(status, MxlError)(status, what)  # type: ignore[call-overload]


def check(status: int, what: str = "") -> None:
    """Raise the matching MxlError subclass unless status is MXL_STATUS_OK."""
    if status != lib.MXL_STATUS_OK:
        raise error_for(status, what)
