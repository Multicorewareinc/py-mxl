#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
#
# Build and install libmxl (https://github.com/dmf-mxl/mxl) so py-mxl can find it.
#
#   scripts/install-libmxl.sh                       # latest supported release -> ~/.local/mxl
#   scripts/install-libmxl.sh --ref main            # upstream development branch (1.2.0-dev)
#   scripts/install-libmxl.sh --prefix /opt/mxl     # system-wide (run with sudo or as a writable user)
#   scripts/install-libmxl.sh --with-tools          # also build mxl-info, mxl-gst-testsrc, ... (needs GStreamer)
#
# ~/.local/mxl and /opt/mxl are searched automatically by py-mxl's build, so after
# installing there `pip install py-mxl` needs no environment variables at all.
#
# Dependencies (the script checks for them):
#   Linux : git cmake (>= 3.24) ninja a C++20 compiler (gcc/g++ or clang) pkg-config curl zip unzip tar
#           Debian/Ubuntu: sudo apt install git cmake ninja-build build-essential pkg-config curl zip unzip tar
#   macOS : Xcode command line tools, then: brew install cmake ninja pkg-config
# libmxl's own C++ dependencies (spdlog, fmt, ...) are fetched by vcpkg; an existing
# $VCPKG_ROOT is reused, otherwise vcpkg is cloned into the cache directory.

set -euo pipefail

REF="v1.1.0"
PREFIX="${HOME}/.local/mxl"
CACHE="${XDG_CACHE_HOME:-${HOME}/.cache}/py-mxl"
WITH_TOOLS=OFF
BUILD_TYPE=Release
JOBS=""
EXTRA_CMAKE_ARGS=()

usage() {
    sed -n '4,20p' "$0" | sed 's/^# \{0,1\}//'
    cat <<EOF

Options:
  --ref <tag|branch>   libmxl git ref to build            (default: ${REF})
  --prefix <dir>       install prefix                      (default: ${PREFIX})
  --cache <dir>        where sources/vcpkg/build live      (default: ${CACHE})
  --with-tools         build the libmxl tools as well (GStreamer dev packages required)
  --debug              Debug build instead of Release
  --jobs <n>           parallel build jobs
  -D<var>=<value>      extra CMake argument, e.g. -DMXL_TARGET_ARCH=armv8.2-a (Raspberry Pi 5)
  -h, --help           this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --ref)        REF="$2"; shift 2 ;;
        --prefix)     PREFIX="$2"; shift 2 ;;
        --cache)      CACHE="$2"; shift 2 ;;
        --with-tools) WITH_TOOLS=ON; shift ;;
        --debug)      BUILD_TYPE=Debug; shift ;;
        --jobs)       JOBS="$2"; shift 2 ;;
        -D*)          EXTRA_CMAKE_ARGS+=("$1"); shift ;;
        -h|--help)    usage; exit 0 ;;
        *)            echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
    esac
done

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }

# ------------------------------------------------------------------ prerequisites
OS="$(uname -s)"
missing=()
for tool in git cmake ninja pkg-config curl zip unzip tar; do
    command -v "$tool" >/dev/null 2>&1 || missing+=("$tool")
done
if [[ "$OS" == "Linux" ]] && ! command -v c++ >/dev/null 2>&1; then missing+=("c++ compiler"); fi
if [[ "$OS" == "Darwin" ]] && ! xcode-select -p >/dev/null 2>&1; then missing+=("Xcode command line tools"); fi
if [[ ${#missing[@]} -gt 0 ]]; then
    echo "missing: ${missing[*]}" >&2
    case "$OS" in
        Linux)  echo "Debian/Ubuntu: sudo apt install git cmake ninja-build build-essential pkg-config curl zip unzip tar" >&2 ;;
        Darwin) echo "macOS: xcode-select --install && brew install cmake ninja pkg-config" >&2 ;;
    esac
    exit 1
fi

cmake_version="$(cmake --version | head -1 | awk '{print $3}')"
if [[ "$(printf '%s\n3.24\n' "$cmake_version" | sort -V | head -1)" != "3.24" ]]; then
    die "cmake ${cmake_version} is too old (libmxl needs >= 3.24). A quick fix: pip install --user cmake"
fi

mkdir -p "$CACHE"
SRC="${CACHE}/mxl-src"
BUILD="${CACHE}/build-${REF//\//_}-${BUILD_TYPE}"

# ------------------------------------------------------------------ vcpkg
if [[ -n "${VCPKG_ROOT:-}" && -f "${VCPKG_ROOT}/scripts/buildsystems/vcpkg.cmake" ]]; then
    say "using vcpkg at ${VCPKG_ROOT}"
else
    VCPKG_ROOT="${CACHE}/vcpkg"
    if [[ ! -d "${VCPKG_ROOT}/.git" ]]; then
        say "cloning vcpkg into ${VCPKG_ROOT}"
        git clone --quiet https://github.com/microsoft/vcpkg.git "$VCPKG_ROOT"
    fi
    if [[ ! -x "${VCPKG_ROOT}/vcpkg" ]]; then
        say "bootstrapping vcpkg"
        "${VCPKG_ROOT}/bootstrap-vcpkg.sh" -disableMetrics
    fi
fi
export VCPKG_ROOT

# ------------------------------------------------------------------ sources
if [[ ! -d "${SRC}/.git" ]]; then
    say "cloning libmxl into ${SRC}"
    git clone --quiet https://github.com/dmf-mxl/mxl.git "$SRC"
fi
say "checking out libmxl ${REF}"
git -C "$SRC" fetch --quiet --tags origin
if git -C "$SRC" rev-parse --verify --quiet "origin/${REF}" >/dev/null; then
    git -C "$SRC" checkout --quiet --detach "origin/${REF}"     # a branch: take the latest commit
else
    git -C "$SRC" checkout --quiet --detach "${REF}"            # a tag or commit
fi

# vcpkg's own baseline must contain the commit libmxl's vcpkg.json pins
git -C "$VCPKG_ROOT" fetch --quiet origin 2>/dev/null || true

# ------------------------------------------------------------------ configure / build / install
# Plain CMake rather than the upstream presets: the v1.1 presets hard-code ~/vcpkg and an
# arm64 triplet. CMAKE_INSTALL_PREFIX is set at configure time so the generated libmxl.pc
# points at the real install location.
cmake_args=(
    -S "$SRC" -B "$BUILD" -G Ninja
    -DCMAKE_BUILD_TYPE="$BUILD_TYPE"
    -DCMAKE_TOOLCHAIN_FILE="${VCPKG_ROOT}/scripts/buildsystems/vcpkg.cmake"
    -DCMAKE_INSTALL_PREFIX="$PREFIX"
    -DBUILD_SHARED_LIBS=ON
    -DBUILD_TESTS=OFF -DBUILD_DOCS=OFF -DBUILD_UTILS=OFF
    -DBUILD_TOOLS="$WITH_TOOLS"
)
if [[ "$OS" == "Darwin" ]]; then
    case "$(uname -m)" in
        arm64)  cmake_args+=(-DVCPKG_TARGET_TRIPLET=arm64-osx) ;;
        x86_64) cmake_args+=(-DVCPKG_TARGET_TRIPLET=x64-osx) ;;
    esac
fi
cmake_args+=("${EXTRA_CMAKE_ARGS[@]+"${EXTRA_CMAKE_ARGS[@]}"}")

say "configuring (first run downloads and builds libmxl's dependencies; this takes a while)"
cmake "${cmake_args[@]}"

say "building"
if [[ -n "$JOBS" ]]; then cmake --build "$BUILD" --parallel "$JOBS"; else cmake --build "$BUILD"; fi

say "installing into ${PREFIX}"
if mkdir -p "$PREFIX" 2>/dev/null && [[ -w "$PREFIX" ]]; then
    cmake --install "$BUILD"
else
    say "${PREFIX} is not writable; using sudo"
    sudo cmake --install "$BUILD"
fi

version="$(sed -n 's/^#define MXL_VERSION_FULL *"\(.*\)"/\1/p' "${PREFIX}/include/mxl/version.h")"
say "libmxl ${version} installed in ${PREFIX}"

case "$PREFIX" in
    "${HOME}/.local/mxl"|/opt/mxl|/usr/local|/usr)
        cat <<EOF

py-mxl will find it automatically:

    pip install py-mxl              # or: pip install ".[numpy]" from a py-mxl checkout
EOF
        ;;
    *)
        cat <<EOF

${PREFIX} is not a default search location; tell the py-mxl build where it is:

    MXL_PREFIX=${PREFIX} pip install py-mxl
EOF
        ;;
esac
if [[ "$WITH_TOOLS" == ON ]]; then
    echo
    echo "Tools are in ${PREFIX}/bin (e.g. mxl-info, mxl-gst-testsrc). Add it to PATH to use them."
fi
