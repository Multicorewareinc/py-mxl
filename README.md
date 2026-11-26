# py-mxl

[![CI](https://github.com/Multicorewareinc/py-mxl/actions/workflows/ci.yml/badge.svg)](https://github.com/Multicorewareinc/py-mxl/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%E2%80%933.13-blue)

Python bindings for the **Media eXchange Layer** ([libmxl](https://github.com/dmf-mxl/mxl)), the media data plane of the EBU Dynamic Media Facility (DMF) architecture.
Read and write video, data and audio flows in an MXL domain from Python. Grain access is zero-copy,
and the GIL is released whenever libmxl blocks.

```python
import mxl

with mxl.Instance("/dev/shm/mxl") as inst, inst.reader(flow_id) as rd:
    for g in rd.grains():                 # recovers from TOO_LATE / TOO_EARLY / writer restarts
        frame = g.array("<u4")            # numpy view straight into the shared ring buffer
```

## Compatibility

| py-mxl | libmxl | Python | Platforms |
| --- | --- | --- | --- |
| 0.2.x | 1.1.x, 1.2 (upstream `main`) | 3.10 – 3.13 | Linux x86-64 / arm64, macOS (Apple Silicon) |

py-mxl compiles against the libmxl headers on your machine, so it always matches the libmxl you
installed. At import time it checks that the loaded library has the same **major** version as the
headers it was built with.

> **libmxl 1.2:** the binding builds and passes its tests against 1.2 unchanged. The new 1.2
> *event flows* show up as `DataFormat.EVENT` but can't be read or written from Python yet.

## Quick start

You need three things: libmxl, py-mxl, and a domain directory.

### 1. Install libmxl

py-mxl does **not** bundle libmxl. The included script builds it from source and installs it
into `~/.local/mxl`, where py-mxl looks by default:

```bash
git clone https://github.com/Multicorewareinc/py-mxl.git && cd py-mxl
scripts/install-libmxl.sh                  # latest release (v1.1.0)
# scripts/install-libmxl.sh --ref main     # or the upstream development branch (1.2.0-dev)
```

The script needs `git cmake (>=3.24) ninja pkg-config` and a C++ compiler:

* **Debian/Ubuntu:** `sudo apt install git cmake ninja-build build-essential pkg-config curl zip unzip tar bison flex`
  (needs g++ ≥ 12. On Ubuntu 22.04, `sudo apt install g++-12` and run the script as
  `CC=gcc-12 CXX=g++-12 scripts/install-libmxl.sh`)
* **macOS:** `xcode-select --install && brew install cmake ninja pkg-config`

libmxl's C++ dependencies come from [vcpkg](https://vcpkg.io). If you already have vcpkg, the
script reuses `$VCPKG_ROOT`. Otherwise it clones vcpkg into `~/.cache/py-mxl`. The first run
compiles those dependencies and takes a few minutes. Run `scripts/install-libmxl.sh --help` for
all options (prefix, tools, Debug builds, extra CMake flags).

Already have libmxl installed? Skip this step. See [Telling the build where libmxl is](#telling-the-build-where-libmxl-is).

### 2. Install py-mxl

```bash
python -m venv .venv && source .venv/bin/activate
pip install ".[numpy]"           # run inside the py-mxl checkout
python -m mxl_doctor             # checks the install and tells you how to fix anything that's off
```

`numpy` is optional, but you need it for array views, the audio helpers and `mxl.v210`.

### 3. Create a domain and run the examples

An MXL *domain* is a directory that holds the flows' shared memory. Every process that talks to
each other must use the same domain.

```bash
# Linux: use tmpfs so flows live in RAM
mkdir -p /dev/shm/mxl && export MXL_DOMAIN=/dev/shm/mxl

# macOS has no /dev/shm; any directory works (see docs/installation.md for a RAM disk)
mkdir -p "$TMPDIR/mxl" && export MXL_DOMAIN="$TMPDIR/mxl"
```

Then, in two terminals with the same `MXL_DOMAIN`:

```bash
python examples/video_testsrc.py                                       # terminal 1: publish a test pattern
python examples/reader.py 77777777-7777-7777-7777-777777777777         # terminal 2: follow it
```

See [examples/README.md](examples/README.md) for the rest (audio, echo filter, snapshots), and
[docs/libmxl-tools.md](docs/libmxl-tools.md) to combine py-mxl with libmxl's GStreamer tools
(`mxl-gst-testsrc`, `mxl-gst-sink`, `mxl-gst-looping-filesrc`).

## Telling the build where libmxl is

The build looks for libmxl in this order. The first match wins:

| # | Source | When to use |
| --- | --- | --- |
| 1 | `MXL_INCLUDE_DIR` + `MXL_LIB_DIR` | An un-installed build tree (`:`-separated lists are allowed) |
| 2 | `MXL_PREFIX` | libmxl installed to a custom prefix |
| 3 | `pkg-config libmxl` | `libmxl.pc` on `PKG_CONFIG_PATH`. A relocated install whose `.pc` names a stale prefix is handled |
| 4 | Default prefixes | `~/.local/mxl`, `/opt/mxl`, `/usr/local`, `/opt/homebrew`, `/usr`. No variables needed |

```bash
MXL_PREFIX=/opt/media/mxl pip install ".[numpy]"

# straight from an un-installed libmxl build tree (version.h is generated into the build dir)
MXL_INCLUDE_DIR=$MXL_SRC/lib/include:$MXL_SRC/build/Linux-GCC-Release/lib/include \
MXL_LIB_DIR=$MXL_SRC/build/Linux-GCC-Release/lib \
pip install ".[numpy]"
```

You only need these variables **while building**. The library directory is embedded as an rpath,
so you never need `LD_LIBRARY_PATH` / `DYLD_LIBRARY_PATH` at runtime. Set `MXL_NO_RPATH=1` to skip
the rpath, e.g. for system-wide installs or wheels repaired with `auditwheel` / `delocate`.

**After upgrading libmxl**, rebuild py-mxl. Skip pip's wheel cache, or pip will reuse the old build:

```bash
pip install --force-reinstall --no-deps --no-cache-dir ".[numpy]"
```

Something not working? Run `python -m mxl_doctor` first, then see
[docs/troubleshooting.md](docs/troubleshooting.md).

## A short tour

**Concepts.** An `Instance` is one per process per domain, and closing it releases everything
created from it. The grain **index** is TAI time × rate, so every process computes the same index
for the same instant. Each flow has exactly one **writer** and any number of passive **readers**.
A processing step publishes a *new* flow (`parents=[input]`) at the same index. It never writes
into its input.

**Video / data (discrete flows)**

```python
src_def = inst.flow_def(src_id)
rd = inst.reader(src_id)
wr = inst.writer(mxl.flowdef.derive(src_def, label="My filter", group="MyFilter"))

for g in rd.grains(stall_timeout=5.0):
    with wr.grain(g.index) as out:        # commits on clean exit, cancels on exception
        out.copy_from(g)                  # payload + flags at C speed
        process(out.array("<u4"))         # writable numpy view
```

**Audio (continuous flows)**

```python
fdef = mxl.flowdef.audio_float32(channels=2, label="Tone", sample_rate=48000)
with inst.writer(fdef) as wr:
    wr.write_samples(wr.rate.current_index(), block)   # block: (channels, count) float32

with inst.reader(audio_id) as rd:
    for s in rd.sample_batches(480):                    # 10 ms batches, with recovery
        a = s.to_array()                                # (channels, 480) copy
```

**Errors.** Every libmxl failure raises a subclass of `mxl.MxlError`: `TooLate`, `TooEarly`,
`Timeout`, `FlowNotFound`, `FlowInvalid`, and so on. They also inherit from the matching built-ins
(`TimeoutError`, `LookupError`, `ValueError`) where that makes sense.

The full guide covers partial grains, sync groups, threading and lifetime rules, and the error
hierarchy: [docs/user-guide.md](docs/user-guide.md). The API reference is in
[docs/api.md](docs/api.md).

## Development

```bash
pip install -e ".[dev]"     # editable install + pytest, ruff, mypy, mkdocs
pytest                      # tests create throwaway domains under /dev/shm or $TMPDIR
ruff check . && mypy
mkdocs serve                # docs preview at http://127.0.0.1:8000
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow and release process.

## License

[Apache-2.0](LICENSE). libmxl is a separate project, also Apache-2.0, by the
[Contributors to the Media eXchange Layer project](https://github.com/dmf-mxl/mxl).
py-mxl does not bundle or redistribute libmxl; it builds against the copy you install.

## Disclaimer

py-mxl is an independent project maintained by MulticoreWare Inc. It is not an official
MXL project release and is not affiliated with, sponsored by or endorsed by the Media eXchange
Layer project, LF Projects, LLC, the Linux Foundation or the European Broadcasting Union (EBU).
Media eXchange Layer (MXL) is a Series of LF Projects, LLC. All trademarks belong to their
respective owners, and names are used only to identify the software py-mxl works with.
