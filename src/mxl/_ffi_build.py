# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-FileCopyrightText: 2025 Contributors to the Media eXchange Layer project.
# SPDX-License-Identifier: Apache-2.0
"""
cffi build script for the libmxl binding (API / out-of-line mode).

Invoked automatically by ``pip install .`` (via ``cffi_modules`` in setup.py);
can also be run directly for an in-place build:  ``python src/mxl/_ffi_build.py``.

libmxl must already be installed; how it is located (MXL_INCLUDE_DIR / MXL_LIB_DIR,
MXL_PREFIX, pkg-config, then well-known prefixes) is documented in ``_locate.py``.

Set MXL_NO_RPATH=1 to skip embedding the library directory as an rpath (e.g. when
libmxl lives in a system library dir, or for relocatable wheels repaired by
auditwheel / delocate).

In API mode cffi compiles the cdef below against the *real* headers, so a
mismatch between this file and the installed libmxl is a build error, not a crash.
"""

from __future__ import annotations

import importlib.util
import os
import sys

from cffi import FFI

# ---------------------------------------------------------------------------
# cdef: the subset of the libmxl v1.x C API that Python can see.
# The declarations below are taken from the public libmxl headers
# (https://github.com/dmf-mxl/mxl, lib/include/mxl/*.h), which are
# Copyright Contributors to the Media eXchange Layer project, licensed Apache-2.0.
# Struct layouts use "...;" so cffi takes sizes/offsets from the real headers.
# ---------------------------------------------------------------------------
CDEF = r"""
    /* ---------------- version.h ---------------- */
    #define MXL_VERSION_MAJOR ...
    #define MXL_VERSION_MINOR ...
    #define MXL_VERSION_PATCH ...

    /* ---------------- mxl.h ---------------- */
    typedef enum mxlStatus {
        MXL_STATUS_OK,
        MXL_ERR_UNKNOWN,
        MXL_ERR_FLOW_NOT_FOUND,
        MXL_ERR_OUT_OF_RANGE_TOO_LATE,
        MXL_ERR_OUT_OF_RANGE_TOO_EARLY,
        MXL_ERR_INVALID_FLOW_READER,
        MXL_ERR_INVALID_FLOW_WRITER,
        MXL_ERR_TIMEOUT,
        MXL_ERR_INVALID_ARG,
        MXL_ERR_CONFLICT,
        MXL_ERR_PERMISSION_DENIED,
        MXL_ERR_FLOW_INVALID,
        ...
    } mxlStatus;

    typedef struct mxlVersionType {
        uint16_t major;
        uint16_t minor;
        uint16_t bugfix;
        uint16_t build;
        char const* full;
    } mxlVersionType;

    typedef struct mxlInstance_t* mxlInstance;

    mxlStatus   mxlGetVersion(mxlVersionType* out_version);
    mxlInstance mxlCreateInstance(char const* in_mxlDomain, char const* in_options);
    mxlStatus   mxlGarbageCollectFlows(mxlInstance in_instance);
    mxlStatus   mxlIsTmpFs(char const* in_path, bool* out_isTmpFs);
    mxlStatus   mxlDestroyInstance(mxlInstance in_instance);

    /* ---------------- rational.h / time.h ---------------- */
    #define MXL_UNDEFINED_INDEX ...

    typedef struct mxlRational_t {
        int64_t numerator;
        int64_t denominator;
    } mxlRational;

    uint64_t mxlGetCurrentIndex(mxlRational const* editRate);
    uint64_t mxlGetNsUntilIndex(uint64_t index, mxlRational const* editRate);
    uint64_t mxlTimestampToIndex(mxlRational const* editRate, uint64_t timestamp);
    uint64_t mxlIndexToTimestamp(mxlRational const* editRate, uint64_t index);
    void     mxlSleepForNs(uint64_t ns);
    void     mxlSleepUntil(uint64_t timestamp);
    uint64_t mxlGetTime(void);

    /* ---------------- dataformat.h ---------------- */
    #define MXL_DATA_FORMAT_GRAIN_SIZE ...
    typedef enum mxlDataFormat {
        MXL_DATA_FORMAT_UNSPECIFIED,
        MXL_DATA_FORMAT_VIDEO,
        MXL_DATA_FORMAT_AUDIO,
        MXL_DATA_FORMAT_DATA,
        ...
    } mxlDataFormat;

    /* ---------------- flowinfo.h ---------------- */
    #define MXL_MAX_PLANES_PER_GRAIN ...

    typedef enum mxlPayloadLocation {
        MXL_PAYLOAD_LOCATION_HOST_MEMORY,
        MXL_PAYLOAD_LOCATION_DEVICE_MEMORY,
        ...
    } mxlPayloadLocation;

    typedef struct mxlCommonFlowConfigInfo_t {
        uint8_t  id[16];
        uint32_t format;
        uint32_t flags;
        mxlRational grainRate;
        uint32_t maxCommitBatchSizeHint;
        uint32_t maxSyncBatchSizeHint;
        uint32_t payloadLocation;
        int32_t  deviceIndex;
        ...;
    } mxlCommonFlowConfigInfo;

    typedef struct mxlDiscreteFlowConfigInfo_t {
        uint32_t sliceSizes[4];
        uint32_t grainCount;
        ...;
    } mxlDiscreteFlowConfigInfo;

    typedef struct mxlContinuousFlowConfigInfo_t {
        uint32_t channelCount;
        uint32_t bufferLength;
        ...;
    } mxlContinuousFlowConfigInfo;

    typedef struct mxlFlowConfigInfo_t {
        mxlCommonFlowConfigInfo common;
        union {
            mxlDiscreteFlowConfigInfo   discrete;
            mxlContinuousFlowConfigInfo continuous;
        };
        ...;
    } mxlFlowConfigInfo;

    typedef struct mxlFlowRuntimeInfo_t {
        uint64_t headIndex;
        uint64_t lastWriteTime;
        uint64_t lastReadTime;
        ...;
    } mxlFlowRuntimeInfo;

    typedef struct mxlFlowInfo_t {
        uint32_t version;
        uint32_t size;
        mxlFlowConfigInfo  config;
        mxlFlowRuntimeInfo runtime;
        ...;
    } mxlFlowInfo;

    /* ---------------- flow.h ---------------- */
    #define MXL_GRAIN_FLAG_INVALID ...

    typedef struct mxlBufferSlice_t {
        void const* pointer;
        size_t size;
    } mxlBufferSlice;

    typedef struct mxlMutableBufferSlice_t {
        void* pointer;
        size_t size;
    } mxlMutableBufferSlice;

    typedef struct mxlWrappedBufferSlice_t {
        mxlBufferSlice fragments[2];
    } mxlWrappedBufferSlice;

    typedef struct mxlMutableWrappedBufferSlice_t {
        mxlMutableBufferSlice fragments[2];
    } mxlMutableWrappedBufferSlice;

    typedef struct mxlWrappedMultiBufferSlice_t {
        mxlWrappedBufferSlice base;
        size_t stride;
        size_t count;
    } mxlWrappedMultiBufferSlice;

    typedef struct mxlMutableWrappedMultiBufferSlice_t {
        mxlMutableWrappedBufferSlice base;
        size_t stride;
        size_t count;
    } mxlMutableWrappedMultiBufferSlice;

    typedef struct mxlGrainInfo_t {
        uint32_t version;
        uint32_t size;
        uint64_t index;
        uint32_t flags;
        uint32_t grainSize;
        uint16_t totalSlices;
        uint16_t validSlices;
        ...;
    } mxlGrainInfo;

    typedef struct mxlFlowReader_t* mxlFlowReader;
    typedef struct mxlFlowWriter_t* mxlFlowWriter;
    typedef struct mxlFlowSynchronizationGroup_t* mxlFlowSynchronizationGroup;

    mxlStatus mxlCreateFlowWriter(mxlInstance instance, char const* flowDef, char const* options,
                                  mxlFlowWriter* writer, mxlFlowConfigInfo* configInfo, bool* created);
    mxlStatus mxlReleaseFlowWriter(mxlInstance instance, mxlFlowWriter writer);
    mxlStatus mxlCreateFlowReader(mxlInstance instance, char const* flowId, char const* options,
                                  mxlFlowReader* reader);
    mxlStatus mxlReleaseFlowReader(mxlInstance instance, mxlFlowReader reader);
    mxlStatus mxlIsFlowActive(mxlInstance instance, char const* flowId, bool* isActive);
    mxlStatus mxlGetFlowDef(mxlInstance instance, char const* flowId, char* buffer, size_t* bufferSize);

    mxlStatus mxlFlowReaderGetInfo(mxlFlowReader reader, mxlFlowInfo* info);
    mxlStatus mxlFlowReaderGetConfigInfo(mxlFlowReader reader, mxlFlowConfigInfo* info);
    mxlStatus mxlFlowReaderGetRuntimeInfo(mxlFlowReader reader, mxlFlowRuntimeInfo* info);

    /* discrete (video / data) */
    mxlStatus mxlFlowReaderGetGrain(mxlFlowReader reader, uint64_t index, uint64_t timeoutNs,
                                    mxlGrainInfo* grain, uint8_t** payload);
    mxlStatus mxlFlowReaderGetGrainSlice(mxlFlowReader reader, uint64_t index, uint16_t minValidSlices,
                                         uint64_t timeoutNs, mxlGrainInfo* grain, uint8_t** payload);
    mxlStatus mxlFlowReaderGetGrainNonBlocking(mxlFlowReader reader, uint64_t index,
                                               mxlGrainInfo* grain, uint8_t** payload);
    mxlStatus mxlFlowReaderGetGrainSliceNonBlocking(mxlFlowReader reader, uint64_t index,
                                                    uint16_t minValidSlices, mxlGrainInfo* grain,
                                                    uint8_t** payload);
    mxlStatus mxlFlowWriterGetGrainInfo(mxlFlowWriter writer, uint64_t index, mxlGrainInfo* grain);
    mxlStatus mxlFlowWriterOpenGrain(mxlFlowWriter writer, uint64_t index,
                                     mxlGrainInfo* grain, uint8_t** payload);
    mxlStatus mxlFlowWriterCancelGrain(mxlFlowWriter writer);
    mxlStatus mxlFlowWriterCommitGrain(mxlFlowWriter writer, mxlGrainInfo const* grain);

    /* continuous (audio) */
    mxlStatus mxlFlowReaderGetMaxReadLengthSamples(mxlFlowReader reader, size_t* maxReadLength);
    mxlStatus mxlFlowReaderGetSamples(mxlFlowReader reader, uint64_t index, size_t count,
                                      uint64_t timeoutNs, mxlWrappedMultiBufferSlice* slices);
    mxlStatus mxlFlowReaderGetSamplesNonBlocking(mxlFlowReader reader, uint64_t index, size_t count,
                                                 mxlWrappedMultiBufferSlice* slices);
    mxlStatus mxlFlowWriterGetMaxWriteLengthSamples(mxlFlowWriter writer, size_t* maxWriteLength);
    mxlStatus mxlFlowWriterOpenSamples(mxlFlowWriter writer, uint64_t index, size_t count,
                                       mxlMutableWrappedMultiBufferSlice* slices);
    mxlStatus mxlFlowWriterCancelSamples(mxlFlowWriter writer);
    mxlStatus mxlFlowWriterCommitSamples(mxlFlowWriter writer);

    /* synchronization groups */
    mxlStatus mxlCreateFlowSynchronizationGroup(mxlInstance instance, mxlFlowSynchronizationGroup* group);
    mxlStatus mxlReleaseFlowSynchronizationGroup(mxlInstance instance, mxlFlowSynchronizationGroup group);
    mxlStatus mxlFlowSynchronizationGroupAddReader(mxlFlowSynchronizationGroup group, mxlFlowReader reader);
    mxlStatus mxlFlowSynchronizationGroupAddPartialGrainReader(mxlFlowSynchronizationGroup group,
                                                               mxlFlowReader reader, uint16_t minValidSlices);
    mxlStatus mxlFlowSynchronizationGroupRemoveReader(mxlFlowSynchronizationGroup group, mxlFlowReader reader);
    mxlStatus mxlFlowSynchronizationGroupWaitForDataAt(mxlFlowSynchronizationGroup group,
                                                       uint64_t timestamp, uint64_t timeoutNs);
"""

SOURCE = r"""
#include <mxl/version.h>
#include <mxl/mxl.h>
#include <mxl/time.h>
#include <mxl/flow.h>
"""


def _load_locate():
    # Load _locate.py by path: the mxl package cannot be imported while it is being built.
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_locate.py")
    spec = importlib.util.spec_from_file_location("_mxl_locate", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses needs the module registered
    spec.loader.exec_module(mod)
    return mod


_locate = _load_locate()
LibmxlNotFound = _locate.LibmxlNotFound


def find_libmxl() -> tuple[list[str], list[str]]:
    """Return (include_dirs, library_dirs) for libmxl, or raise LibmxlNotFound."""
    found = _locate.find_libmxl()
    for note in found.notes:
        print(f"py-mxl: note: {note}", file=sys.stderr)
    if found.version and found.version < _locate.MIN_VERSION:
        raise LibmxlNotFound(
            f"libmxl {found.version_str} found via {found.source} is too old; "
            f"py-mxl needs >= {'.'.join(map(str, _locate.MIN_VERSION))}."
        )
    print(f"py-mxl: using libmxl {found.version_str} ({found.source})", file=sys.stderr)
    return found.include_dirs, found.library_dirs


# setup.py commands that only produce metadata or a source archive and never compile.
# cffi still executes this script for them, so they must not require libmxl.
_NO_COMPILE_COMMANDS = {"sdist", "egg_info", "dist_info", "--version", "--name"}


def make_builder() -> FFI:
    try:
        inc, lib = find_libmxl()
    except LibmxlNotFound:
        if _NO_COMPILE_COMMANDS.intersection(sys.argv[1:]) and not {"build_ext", "bdist_wheel"}.intersection(sys.argv[1:]):
            inc, lib = [], []  # placeholder: nothing is compiled by these commands
        else:
            raise
    extra_link_args: list[str] = []
    if os.environ.get("MXL_NO_RPATH", "0") in ("", "0", "false", "False"):
        extra_link_args += [f"-Wl,-rpath,{d}" for d in lib]

    print(f"py-mxl: building against libmxl  include={inc}  lib={lib}", file=sys.stderr)
    ffi = FFI()
    ffi.cdef(CDEF)
    ffi.set_source(
        "mxl._mxl_cffi",
        SOURCE,
        include_dirs=inc,
        library_dirs=lib,
        libraries=["mxl"],
        extra_link_args=extra_link_args,
    )
    return ffi


ffibuilder = make_builder()

if __name__ == "__main__":
    # In-place build for development: writes mxl/_mxl_cffi.*.so next to this file.
    here = os.path.dirname(os.path.abspath(__file__))
    ffibuilder.compile(tmpdir=os.path.dirname(here), verbose=True)
