#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
#
# Build and install libmxl (https://github.com/dmf-mxl/mxl) so py-mxl can find it.
#
#   scripts/install-libmxl.sh                       # latest supported release -> ~/.local/mxl
#   scripts/install-libmxl.sh --ref main            # upstream development branch (1.2.0-dev)
#   scripts/install-libmxl.sh --prefix /opt/mxl     # system-wide (run with sudo or as a writable user)
#   scripts/install-libmxl.sh --with-tools          # also mxl-info and the mxl-gst-* GStreamer tools (needs GStreamer)
#
# ~/.local/mxl and /opt/mxl are searched automatically by py-mxl's build, so after
# installing there `pip install .` in the py-mxl checkout needs no environment variables at all.
#
# Dependencies (the script checks for them):
#   Linux : git cmake (>= 3.24) ninja a C++20 compiler (g++ >= 12 or clang++ >= 14) pkg-config curl zip unzip tar
#           Debian/Ubuntu: sudo apt install git cmake ninja-build build-essential pkg-config curl zip unzip tar bison flex
#           Ubuntu 22.04's default g++ is 11, too old: sudo apt install g++-12, then run with CC=gcc-12 CXX=g++-12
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
  --with-tools         also build the libmxl tools (mxl-info, mxl-gst-testsrc/-sink/-looping-filesrc)
                       and the looping_filesrc GStreamer plugin (GStreamer dev packages required)
  --debug              Debug build instead of Release
  --jobs <n>           parallel build jobs
  -D<var>=<value>      extra CMake argument, e.g. -DMXL_TARGET_ARCH=armv8.2-a (Raspberry Pi 5)
  -h, --help           this help
EOF
}

ORIG_ARGS="$*"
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
CXX_BIN="${CXX:-c++}"
CC_BIN="${CC:-cc}"
if [[ "$OS" == "Linux" ]]; then
    command -v "$CXX_BIN" >/dev/null 2>&1 || missing+=("C++ compiler ($CXX_BIN)")
    command -v "$CC_BIN" >/dev/null 2>&1 || missing+=("C compiler ($CC_BIN)")
fi
if [[ "$OS" == "Darwin" ]] && ! xcode-select -p >/dev/null 2>&1; then missing+=("Xcode command line tools"); fi
if [[ ${#missing[@]} -gt 0 ]]; then
    echo "missing: ${missing[*]}" >&2
    case "$OS" in
        Linux)  echo "Debian/Ubuntu: sudo apt install git cmake ninja-build build-essential pkg-config curl zip unzip tar bison flex" >&2 ;;
        Darwin) echo "macOS: xcode-select --install && brew install cmake ninja pkg-config" >&2 ;;
    esac
    exit 1
fi

# libmxl and its dependencies (ada-url in particular) need C++20: g++ >= 12 or clang++ >= 14.
# `gcc` and `g++` can be different versions (e.g. Ubuntu 22.04 with gcc-12 but g++-11), so check
# the C++ compiler that CMake will actually use.
cxx_version="$("$CXX_BIN" -dumpfullversion -dumpversion 2>/dev/null | head -1)"
cxx_major="${cxx_version%%.*}"
if "$CXX_BIN" --version 2>/dev/null | grep -qi clang; then cxx_kind=clang; cxx_min=14; else cxx_kind=gcc; cxx_min=12; fi
if [[ "$cxx_major" =~ ^[0-9]+$ ]] && (( cxx_major < cxx_min )); then
    {
        echo "error: $CXX_BIN is ${cxx_kind} ${cxx_version}; libmxl needs ${cxx_kind} >= ${cxx_min} (C++20)."
        if [[ "$cxx_kind" == gcc ]]; then
            echo "  Install a newer g++ and point the build at it, e.g. on Ubuntu 22.04:"
            echo "    sudo apt install g++-12"
            echo "    CC=gcc-12 CXX=g++-12 $0${ORIG_ARGS:+ $ORIG_ARGS}"
        else
            echo "  Install a newer clang and run with CC=clang-<ver> CXX=clang++-<ver>."
        fi
    } >&2
    exit 1
fi

cmake_version="$(cmake --version | head -1 | awk '{print $3}')"
if [[ "$(printf '%s\n3.24\n' "$cmake_version" | sort -V | head -1)" != "3.24" ]]; then
    die "cmake ${cmake_version} is too old (libmxl needs >= 3.24). A quick fix: pip install --user cmake"
fi

mkdir -p "$CACHE"
SRC="${CACHE}/mxl-src"
BUILD="${CACHE}/build-${REF//\//_}-${BUILD_TYPE}"
# A configure that failed half-way caches its compiler choice; start such a build dir afresh.
if [[ -d "$BUILD" && ! -f "$BUILD/build.ninja" ]]; then
    rm -rf "$BUILD"
fi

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

# libmxl skips the mxl-gst-* tools *silently* when GStreamer's development files are missing,
# so check for them here rather than leave the user wondering where the tools went.
if [[ "$WITH_TOOLS" == ON ]]; then
    gst_missing=()
    gst_errors=""
    for m in gstreamer-1.0 gstreamer-base-1.0 gstreamer-app-1.0 gstreamer-audio-1.0 gstreamer-video-1.0; do
        # --exists also needs every package the .pc file requires (glib-2.0, ...), as CMake does;
        # keep pkg-config's own explanation, it names the dependency that is actually missing.
        if ! err="$(pkg-config --exists --print-errors "$m" 2>&1)"; then
            gst_missing+=("$m")
            if [[ -n "$err" ]]; then gst_errors+="${err}"$'\n'; fi
        fi
    done
    if [[ ${#gst_missing[@]} -gt 0 ]]; then
        {
            echo "error: --with-tools needs the GStreamer development files (not usable: ${gst_missing[*]})."
            if [[ -n "$gst_errors" ]]; then
                echo "  pkg-config says:"
                printf '%s' "$gst_errors" | sort -u | sed 's/^/    /'
                echo "  If those name a package other than GStreamer, install its -dev package (or fix the"
                echo "  half-installed one, e.g. sudo apt install -f), then run this script again."
            fi
            case "$OS" in
                Linux)  echo "  Debian/Ubuntu: sudo apt install libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev libunwind-dev libdw-dev \\"
                        echo "                   gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav gstreamer1.0-x" ;;
                Darwin) echo "  macOS: brew install gstreamer" ;;
            esac
        } >&2
        exit 1
    fi
fi

# libmxl v1.1.x depends on pcapplusplus -> libpcap, whose vcpkg port needs bison and flex
# (upstream main dropped it). macOS ships both with the Xcode command line tools.
if [[ "$OS" == "Linux" ]] && grep -q '"pcapplusplus"' "${SRC}/vcpkg.json" 2>/dev/null; then
    need=()
    for tool in bison flex; do command -v "$tool" >/dev/null 2>&1 || need+=("$tool"); done
    if [[ ${#need[@]} -gt 0 ]]; then
        die "libmxl ${REF} needs ${need[*]} to build its libpcap dependency: sudo apt install ${need[*]}"
    fi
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
    -DBUILD_TESTS=OFF -DBUILD_DOCS=OFF
    -DBUILD_TOOLS="$WITH_TOOLS"
    -DBUILD_UTILS="$WITH_TOOLS"     # utils/ holds the looping_filesrc plugin mxl-gst-looping-filesrc loads
)
if [[ "$OS" == "Darwin" ]]; then
    case "$(uname -m)" in
        arm64)  cmake_args+=(-DVCPKG_TARGET_TRIPLET=arm64-osx) ;;
        x86_64) cmake_args+=(-DVCPKG_TARGET_TRIPLET=x64-osx) ;;
    esac
fi
if [[ "$WITH_TOOLS" == ON ]]; then
    # The mxl-gst-* tools set no install rpath upstream, so once installed they can't find libmxl
    # ("Library not loaded: @rpath/libmxl.1.dylib" / "libmxl.so.1: cannot open shared object file").
    # Give targets without their own INSTALL_RPATH one relative to the binary.
    if [[ "$OS" == Darwin ]]; then
        cmake_args+=(-DCMAKE_INSTALL_RPATH="@loader_path/../lib")
    else
        cmake_args+=(-DCMAKE_INSTALL_RPATH='$ORIGIN/../lib;$ORIGIN/../lib64')
    fi
    # libmxl v1.1.x's looping_filesrc plugin does `#include <gstreamer-1.0/gst/gstinfo.h>`, which only
    # resolves when GStreamer lives under a default include dir (fixed upstream after 1.1). Add
    # GStreamer's prefix include dir for e.g. Homebrew; never add /usr/include, which breaks GCC.
    gst_inc="$(pkg-config --variable=includedir gstreamer-1.0 2>/dev/null || true)"
    if [[ -n "$gst_inc" && "$gst_inc" != /usr/include ]]; then
        cmake_args+=(-DCMAKE_CXX_FLAGS="-I${gst_inc}")
    fi
fi
cmake_args+=("${EXTRA_CMAKE_ARGS[@]+"${EXTRA_CMAKE_ARGS[@]}"}")

say "configuring with ${CXX_BIN} (${cxx_kind} ${cxx_version:-?}); the first run downloads and builds libmxl's dependencies, which takes a while"
if ! CC="$CC_BIN" CXX="$CXX_BIN" cmake "${cmake_args[@]}"; then
    {
        echo
        echo "error: configuring libmxl failed."
        recent="$(ls -t "${VCPKG_ROOT}"/buildtrees/*/*-err.log 2>/dev/null | head -3)"
        if [[ -n "$recent" ]]; then
            echo "  If a vcpkg dependency failed to build, its logs are here (newest first):"
            while read -r log; do echo "    $log"; done <<< "$recent"
        fi
        echo "  See the troubleshooting guide: docs/troubleshooting.md"
    } >&2
    exit 1
fi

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

    pip install ".[numpy]"          # inside the py-mxl checkout
EOF
        ;;
    *)
        cat <<EOF

${PREFIX} is not a default search location; tell the py-mxl build where it is:

    MXL_PREFIX=${PREFIX} pip install ".[numpy]"     # inside the py-mxl checkout
EOF
        ;;
esac
if [[ "$WITH_TOOLS" == ON ]]; then
    plugin="$(find "$PREFIX" -name 'liblooping_filesrc.*' \( -name '*.so' -o -name '*.dylib' \) 2>/dev/null | head -1)"
    echo
    echo "Tools installed in ${PREFIX}/bin. To use them in a shell (add to ~/.bashrc to keep):"
    echo
    echo "    export PATH=\"${PREFIX}/bin:\$PATH\""
    if [[ -n "$plugin" ]]; then
        echo "    export GST_PLUGIN_PATH=\"$(dirname "$plugin")\${GST_PLUGIN_PATH:+:\$GST_PLUGIN_PATH}\"   # for mxl-gst-looping-filesrc"
    fi
    echo
    echo "See docs/libmxl-tools.md for how to use them together with py-mxl."
fi
