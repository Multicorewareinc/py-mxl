# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Locate an installed libmxl (headers + shared library).

Pure standard library and free of package-relative imports: it is loaded by file path
from the cffi build script (``_ffi_build.py``) and from ``mxl_doctor``, neither of which
can import the ``mxl`` package (its compiled extension may not exist yet).

Search order (first hit wins):

  1. ``MXL_INCLUDE_DIR`` / ``MXL_LIB_DIR``  explicit dirs (os.pathsep-separated lists allowed)
  2. ``MXL_PREFIX``                         an install prefix (<prefix>/include, <prefix>/lib[64])
  3. ``pkg-config libmxl``                  honours PKG_CONFIG_PATH; PKG_CONFIG selects the binary.
                                            A relocated install whose .pc still names the old
                                            prefix is handled via the .pc file's own location.
  4. well-known prefixes                    ~/.local/mxl, /opt/mxl, /usr/local, /opt/homebrew, /usr
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

#: Oldest libmxl release py-mxl is tested against.
MIN_VERSION = (1, 1, 0)

DEFAULT_PREFIXES = ("~/.local/mxl", "/opt/mxl", "/usr/local", "/opt/homebrew", "/usr")

_LIB_NAMES = ("libmxl.dylib", "libmxl.so") if sys.platform == "darwin" else ("libmxl.so", "libmxl.dylib")


class LibmxlNotFound(RuntimeError):
    pass


@dataclass
class Libmxl:
    include_dirs: list[str]
    library_dirs: list[str]
    source: str  # human-readable description of how it was found
    version: tuple[int, int, int] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def version_str(self) -> str:
        return ".".join(map(str, self.version)) if self.version else "unknown"


# ---------------------------------------------------------------------------- helpers
def _split(value: str | None) -> list[str]:
    return [os.path.expanduser(p) for p in (value or "").split(os.pathsep) if p]


def _has_header(dirs: list[str], name: str) -> bool:
    return any(os.path.isfile(os.path.join(d, "mxl", name)) for d in dirs)


def _has_lib(dirs: list[str]) -> bool:
    return any(os.path.exists(os.path.join(d, n)) for d in dirs for n in _LIB_NAMES)


def header_version(include_dirs: list[str]) -> tuple[int, int, int] | None:
    """Parse MXL_VERSION_{MAJOR,MINOR,PATCH} from mxl/version.h."""
    for d in include_dirs:
        path = os.path.join(d, "mxl", "version.h")
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            parts = [re.search(rf"#define\s+MXL_VERSION_{k}\s+(\d+)", text) for k in ("MAJOR", "MINOR", "PATCH")]
            if all(parts):
                return tuple(int(m.group(1)) for m in parts)  # type: ignore[union-attr,return-value]
    return None


def _prefix_dirs(prefix: str) -> tuple[list[str], list[str]]:
    prefix = os.path.expanduser(prefix)
    inc = [os.path.join(prefix, "include")]
    lib = [d for d in (os.path.join(prefix, "lib64"), os.path.join(prefix, "lib")) if os.path.isdir(d)]
    return inc, lib


def _pkg_config(*args: str) -> str:
    exe = os.environ.get("PKG_CONFIG") or shutil.which("pkg-config") or shutil.which("pkgconf")
    if not exe:
        raise LibmxlNotFound("pkg-config is not installed")
    if args[0] != "--exists" and subprocess.call([exe, "--exists", "libmxl"]) != 0:
        raise LibmxlNotFound("libmxl.pc is not on PKG_CONFIG_PATH")
    try:
        return subprocess.check_output([exe, *args, "libmxl"], text=True, stderr=subprocess.PIPE).strip()
    except subprocess.CalledProcessError as e:
        raise LibmxlNotFound((e.stderr or "").strip() or f"pkg-config {' '.join(args)} libmxl failed") from None


def _from_pkg_config(notes: list[str]) -> tuple[list[str], list[str]]:
    try:
        inc = [f[2:] for f in shlex.split(_pkg_config("--cflags-only-I")) if f.startswith("-I")]
        lib = [f[2:] for f in shlex.split(_pkg_config("--libs-only-L")) if f.startswith("-L")]
    except LibmxlNotFound:
        # libmxl.pc has "Requires.private: spdlog"; some pkg-config versions refuse --cflags
        # when spdlog.pc is not on the path. Plain variables still work.
        inc = [_pkg_config("--variable=includedir")]
        lib = [_pkg_config("--variable=libdir")]
    if not (_has_header(inc, "mxl.h") and _has_lib(lib)):
        # `cmake --install --prefix X` copies a libmxl.pc that still names the configure-time
        # prefix. Trust the .pc file's location instead: <prefix>/lib[64]/pkgconfig/libmxl.pc.
        pcdir = _pkg_config("--variable=pcfiledir")
        prefix = os.path.dirname(os.path.dirname(os.path.realpath(pcdir)))
        pinc, plib = _prefix_dirs(prefix)
        if _has_header(pinc, "mxl.h") and _has_lib(plib):
            notes.append(f"libmxl.pc names a prefix that does not exist; using its location {prefix} instead")
            return pinc, plib
    return inc, lib


# ---------------------------------------------------------------------------- search
def _candidates(env: dict[str, str]):
    """Yield (source, include_dirs, library_dirs, notes) in priority order."""
    inc, lib = _split(env.get("MXL_INCLUDE_DIR")), _split(env.get("MXL_LIB_DIR"))
    prefix = env.get("MXL_PREFIX")
    if inc and lib:
        yield "MXL_INCLUDE_DIR / MXL_LIB_DIR", inc, lib, [], True
        return
    if prefix:
        pinc, plib = _prefix_dirs(prefix)
        yield f"MXL_PREFIX={prefix}", inc or pinc, lib or plib, [], True
        return
    if inc or lib:
        yield "MXL_INCLUDE_DIR / MXL_LIB_DIR", inc, lib, ["set both MXL_INCLUDE_DIR and MXL_LIB_DIR"], True
        return
    notes: list[str] = []
    try:
        yield "pkg-config", *_from_pkg_config(notes), notes, False
    except LibmxlNotFound as e:
        yield "pkg-config", [], [], [str(e)], False
    for p in DEFAULT_PREFIXES:
        pinc, plib = _prefix_dirs(p)
        yield f"default prefix {os.path.expanduser(p)}", pinc, plib, [], False


def _problems(inc: list[str], lib: list[str], explicit: bool) -> list[str]:
    has_h, has_lib = _has_header(inc, "mxl.h"), _has_lib(lib)
    if not explicit and not has_h and not has_lib:
        return ["no libmxl here"]
    problems = []
    if not has_h:
        problems.append(f"mxl/mxl.h not in {inc or '[]'}")
    elif not _has_header(inc, "version.h"):
        problems.append(
            f"mxl/version.h not in {inc} - it is generated by CMake: point at an *installed* "
            "prefix, or add the build tree's lib/include to MXL_INCLUDE_DIR"
        )
    if not has_lib:
        problems.append(f"libmxl shared library not in {lib or '[]'}")
    return problems


def find_libmxl(env: dict[str, str] | None = None) -> Libmxl:
    """Return the first usable libmxl, or raise LibmxlNotFound with a step-by-step explanation.

    When the user set MXL_* variables explicitly, a bad location is an error (no silent fallback).
    """
    env = dict(os.environ if env is None else env)
    tried: list[str] = []
    for source, inc, lib, notes, explicit in _candidates(env):
        problems = _problems(inc, lib, explicit)
        if not (inc or lib) and notes:
            problems = []  # the notes already say why this source produced nothing
        elif not problems:
            return Libmxl(inc, lib, source, header_version(inc), notes)
        tried.append(f"  - {source}: " + "; ".join(notes + problems))
        if explicit:
            break
    raise LibmxlNotFound(
        "Could not locate libmxl. Tried:\n" + "\n".join(tried) + "\n\n"
        "Install libmxl first (see scripts/install-libmxl.sh, or `cmake --install <build-dir>`),\n"
        "then either install it to one of the default prefixes, or set ONE of:\n"
        "  * MXL_PREFIX=<prefix>                       (e.g. ~/.local/mxl)\n"
        "  * PKG_CONFIG_PATH=<prefix>/lib/pkgconfig\n"
        "  * MXL_INCLUDE_DIR=... and MXL_LIB_DIR=...   (os.pathsep-separated lists allowed)\n"
        "Run `python -m mxl_doctor` for a full diagnosis."
    )
