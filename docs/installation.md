# Installation

py-mxl is a thin [cffi](https://cffi.readthedocs.io) binding that is **compiled against the libmxl
installed on your machine**. Installing it has three parts:

1. Install libmxl: headers, shared library, and the generated `mxl/version.h`.
2. Build and install py-mxl, telling the build where libmxl is if it isn't in a default location.
3. Create an MXL domain directory and point `MXL_DOMAIN` at it.

`python -m mxl_doctor` checks all three and prints the fix for anything that's wrong.

## Prerequisites

| | Linux (Debian/Ubuntu) | macOS |
| --- | --- | --- |
| Build tools | `sudo apt install git cmake ninja-build build-essential pkg-config curl zip unzip tar bison flex` | `xcode-select --install` then `brew install cmake ninja pkg-config` |
| C++ compiler | g++ ≥ 12 or clang++ ≥ 14 (C++20). On Ubuntu 22.04: `sudo apt install g++-12` and run the script with `CC=gcc-12 CXX=g++-12` | Xcode's clang is recent enough |
| Python | 3.10 – 3.13 with `venv` (`sudo apt install python3-venv`) | python.org, Homebrew or `uv` |
| CMake | ≥ 3.24. On Ubuntu 22.04 use `pip install --user cmake` | Homebrew's is recent enough |

## Step 1: libmxl

### Option A: the install script (recommended)

```bash
scripts/install-libmxl.sh                        # v1.1.0 → ~/.local/mxl
scripts/install-libmxl.sh --ref main             # upstream development branch (1.2.0-dev)
scripts/install-libmxl.sh --ref v1.1.0 --prefix /opt/mxl   # system-wide; uses sudo if needed
scripts/install-libmxl.sh --with-tools           # also mxl-info, mxl-gst-testsrc, ... (needs GStreamer dev packages)
```

What the script does:

* Clones libmxl into `~/.cache/py-mxl/mxl-src` and checks out `--ref`.
* Reuses `$VCPKG_ROOT` if it's set. Otherwise it clones and bootstraps vcpkg into
  `~/.cache/py-mxl/vcpkg`. vcpkg fetches libmxl's C++ dependencies (spdlog, fmt, picojson, ...);
  the first configure compiles them, which takes a few minutes.
* Configures with plain CMake and `CMAKE_INSTALL_PREFIX=<prefix>`, so the generated `libmxl.pc`
  points at the real location. It builds only the shared library by default.
* Installs into the prefix and prints the exact `pip install` command to run next.

On ARM boards older than armv8.5-a (e.g. Raspberry Pi), pass the architecture through:
`scripts/install-libmxl.sh -DMXL_TARGET_ARCH=armv8.2-a`.

### Option B: you already build libmxl yourself

Install it to a prefix and use that prefix in step 2:

```bash
cmake --preset Linux-GCC-Release -DCMAKE_INSTALL_PREFIX=$HOME/.local/mxl
cmake --build build/Linux-GCC-Release
cmake --install build/Linux-GCC-Release
```

> **Set the prefix at configure time.** `cmake --install --prefix X` copies the files to X, but
> leaves `libmxl.pc` pointing at the preset's own install directory. py-mxl detects and works
> around this, but other pkg-config users won't. Prefer `-DCMAKE_INSTALL_PREFIX` when configuring.

You can also build py-mxl against an **un-installed build tree**. You then need both the source
include directory and the build tree's generated include directory, which holds `mxl/version.h`:

```bash
export MXL_INCLUDE_DIR=$MXL_SRC/lib/include:$MXL_SRC/build/Darwin-Clang-Release/lib/include
export MXL_LIB_DIR=$MXL_SRC/build/Darwin-Clang-Release/lib
```

## Step 2: py-mxl

```bash
python -m venv .venv && source .venv/bin/activate
pip install ".[numpy]"                  # run inside the py-mxl checkout
```

py-mxl is always built from source against your libmxl. You can also install straight from
GitHub without a checkout:
`pip install "py-mxl[numpy] @ git+https://github.com/Multicorewareinc/py-mxl.git"`.

Extras: `numpy` (array views, audio helpers, `mxl.v210`), `examples` (numpy + Pillow), `test`,
`docs`, `dev`.

### How the build finds libmxl

The first match wins:

| # | Source | Notes |
| --- | --- | --- |
| 1 | `MXL_INCLUDE_DIR` + `MXL_LIB_DIR` | Explicit directories, `os.pathsep`-separated lists allowed. If they're wrong, the build fails rather than guessing. |
| 2 | `MXL_PREFIX` | `<prefix>/include` and `<prefix>/lib64` or `<prefix>/lib` |
| 3 | `pkg-config libmxl` | Honours `PKG_CONFIG_PATH` (`PKG_CONFIG` picks the binary). If the `.pc` names a prefix that doesn't exist, the `.pc` file's own location is used. |
| 4 | Default prefixes | `~/.local/mxl`, `/opt/mxl`, `/usr/local`, `/opt/homebrew`, `/usr` |

The build prints what it chose, e.g. `py-mxl: using libmxl 1.2.0 (MXL_PREFIX=...)`. Add `-v` to
`pip install` to see it.

These variables matter **only at build time**. The libmxl directory is embedded as an rpath, so
nothing extra is needed at runtime. Set `MXL_NO_RPATH=1` to skip the rpath when libmxl is in a
system directory, or when you repair wheels with `auditwheel` / `delocate`.

### Upgrading libmxl

Since py-mxl is compiled against the headers, rebuild it after upgrading libmxl. Bypass pip's
wheel cache, otherwise pip reinstalls the wheel it built last time:

```bash
pip install --force-reinstall --no-deps --no-cache-dir ".[numpy]"
python -m mxl_doctor
```

Within one major version, an old build keeps working with a newer library, but it can't use any new
API. A different major version is refused at import time.

## Step 3: the MXL domain

The domain is the directory where flows live, and every cooperating process must use the same one.
`mxl.Instance()` with no argument and all the examples read `$MXL_DOMAIN`.

### Linux

```bash
mkdir -p /dev/shm/mxl
export MXL_DOMAIN=/dev/shm/mxl        # add to ~/.bashrc to keep it
```

`/dev/shm` is tmpfs (RAM-backed), which is what MXL is designed for. In containers, give
`/dev/shm` enough room (`docker run --shm-size=1g ...`) and share it between the containers
that exchange flows.

### macOS

macOS has no `/dev/shm`. Any directory works for development:

```bash
mkdir -p "$TMPDIR/mxl" && export MXL_DOMAIN="$TMPDIR/mxl"
```

For RAM-backed flows like on Linux, create a RAM disk. This one is 1 GiB (2,097,152 × 512-byte
sectors):

```bash
diskutil erasevolume APFS mxldomain $(hdiutil attach -nomount ram://2097152)
export MXL_DOMAIN=/Volumes/mxldomain
```

The doctor still says "not on tmpfs", because libmxl only recognises Linux tmpfs. That's harmless.

## Verify

```bash
python -m mxl_doctor
pip install ".[test]" && pytest         # from a checkout: 50+ tests in a few seconds
```
