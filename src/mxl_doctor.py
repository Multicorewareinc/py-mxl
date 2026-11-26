# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Diagnose a py-mxl installation:   python -m mxl_doctor   (or: py-mxl-doctor)

Checks, in order: where a (re)build would find libmxl, whether the compiled extension
is installed and imports, which libmxl it loads at runtime, and whether $MXL_DOMAIN
is usable. Every failure is printed with the command that fixes it.

This is a top-level module on purpose: it must keep working when ``import mxl``
fails, which is exactly when it is needed.
"""

from __future__ import annotations

import glob
import importlib.util
import os
import platform
import shutil
import subprocess
import sys

_USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
OK, WARN, FAIL = (("\033[32m✔\033[0m", "\033[33m!\033[0m", "\033[31m✘\033[0m") if _USE_COLOR
                  else ("[ok]  ", "[warn]", "[FAIL]"))


class Report:
    def __init__(self) -> None:
        self.failures = 0

    def section(self, title: str) -> None:
        print(f"\n{title}")

    def ok(self, msg: str) -> None:
        print(f"  {OK} {msg}")

    def warn(self, msg: str, fix: str | None = None) -> None:
        print(f"  {WARN} {msg}")
        if fix:
            print(f"      → {fix}")

    def fail(self, msg: str, fix: str | None = None) -> None:
        self.failures += 1
        print(f"  {FAIL} {msg}")
        if fix:
            for line in fix.splitlines():
                print(f"      → {line}")


def _load_locate(pkg_dir: str):
    path = os.path.join(pkg_dir, "_locate.py")
    spec = importlib.util.spec_from_file_location("_mxl_locate", path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _linked_libmxl(ext_path: str) -> str | None:
    """Path of the libmxl the extension links to, as the dynamic linker sees it."""
    tool = ["otool", "-L"] if sys.platform == "darwin" else ["ldd"]
    if not shutil.which(tool[0]):
        return None
    try:
        out = subprocess.check_output([*tool, ext_path], text=True, stderr=subprocess.STDOUT)
    except (subprocess.CalledProcessError, OSError):
        return None
    for line in out.splitlines():
        if "libmxl" in line:
            return line.strip()
    return None


def check_install(r: Report) -> tuple[str | None, object]:
    r.section("py-mxl package")
    spec = importlib.util.find_spec("mxl")  # does not execute mxl/__init__.py
    if spec is None or not spec.submodule_search_locations:
        r.fail("py-mxl is not installed in this interpreter", "git clone https://github.com/Multicorewareinc/py-mxl && cd py-mxl && pip install '.[numpy]'")
        return None, None
    pkg_dir = list(spec.submodule_search_locations)[0]
    r.ok(f"package at {pkg_dir}")
    cwd_shadow = [p for p in ("mxl.py", "mxl") if os.path.exists(os.path.join(os.getcwd(), p))
                  and os.path.realpath(os.path.join(os.getcwd(), p)) != os.path.realpath(pkg_dir)]
    if cwd_shadow:
        r.warn(f"./{cwd_shadow[0]} in the current directory shadows the installed package",
               "rename it, or run from another directory")
    exts = glob.glob(os.path.join(pkg_dir, "_mxl_cffi*.so")) + glob.glob(os.path.join(pkg_dir, "_mxl_cffi*.pyd"))
    if not exts:
        r.fail("compiled extension mxl/_mxl_cffi is missing",
               "reinstall so it is compiled (in your py-mxl checkout):  pip install --force-reinstall --no-deps --no-cache-dir .")
        return pkg_dir, None
    r.ok(f"extension {os.path.basename(exts[0])}")
    linked = _linked_libmxl(exts[0])
    if linked:
        r.ok(f"links {linked}")
    return pkg_dir, exts[0]


def check_build_discovery(r: Report, pkg_dir: str | None, working: bool) -> None:
    r.section("libmxl discovery (used when py-mxl is built)")
    for var in ("MXL_PREFIX", "MXL_INCLUDE_DIR", "MXL_LIB_DIR", "PKG_CONFIG_PATH"):
        if os.environ.get(var):
            r.ok(f"{var}={os.environ[var]}")
    locate = _load_locate(pkg_dir) if pkg_dir else None
    if locate is None:
        r.warn("skipped (py-mxl not installed)")
        return
    try:
        found = locate.find_libmxl()
    except locate.LibmxlNotFound as e:
        if working:
            r.warn("the installed py-mxl works, but a rebuild would not find libmxl "
                   "(set the same variables you used when installing it)")
            for line in str(e).splitlines()[:-1]:
                print(f"        {line}")
        else:
            r.fail("libmxl not found - building py-mxl will fail", str(e))
        return
    r.ok(f"libmxl {found.version_str} via {found.source}")
    r.ok(f"include {os.pathsep.join(found.include_dirs)}")
    r.ok(f"lib     {os.pathsep.join(found.library_dirs)}")
    for note in found.notes:
        r.warn(note)
    if found.version and found.version < locate.MIN_VERSION:
        r.fail(f"libmxl {found.version_str} is older than the supported minimum "
               f"{'.'.join(map(str, locate.MIN_VERSION))}", "install a newer libmxl (scripts/install-libmxl.sh)")


def check_import(r: Report, ext: object):
    r.section("import mxl")
    if ext is None:
        r.warn("skipped (no compiled extension)")
        return None
    try:
        import mxl
    except ImportError as e:
        r.fail(f"import failed: {e}",
               "the extension cannot find or use libmxl. Rebuild against the libmxl you have installed:\n"
               "pip install --force-reinstall --no-deps --no-cache-dir .   (in your py-mxl checkout)")
        return None
    rt = mxl.libmxl_version()
    hdr = ".".join(map(str, mxl.HEADER_VERSION))
    r.ok(f"py-mxl {mxl.__version__}, built against libmxl headers {hdr}")
    r.ok(f"runtime libmxl {rt.full or '.'.join(map(str, rt[:3]))}")
    if (rt.major, rt.minor) != tuple(mxl.HEADER_VERSION[:2]):
        r.warn(f"runtime libmxl {rt.major}.{rt.minor} differs from build-time headers {hdr}",
               "fine within a major version; rebuild py-mxl to use new libmxl features")
    return mxl


def check_domain(r: Report, mxl) -> None:
    r.section("MXL domain")
    domain = os.environ.get("MXL_DOMAIN")
    if not domain:
        example = "/dev/shm/mxl" if os.path.isdir("/dev/shm") else "$TMPDIR/mxl"
        r.warn("MXL_DOMAIN is not set (needed by mxl.Instance() with no argument and by the examples)",
               f"mkdir -p {example} && export MXL_DOMAIN={example}")
        return
    if not os.path.isdir(domain):
        r.fail(f"MXL_DOMAIN={domain} does not exist", f"mkdir -p {domain}")
        return
    if not os.access(domain, os.W_OK):
        r.fail(f"MXL_DOMAIN={domain} is not writable by this user")
        return
    r.ok(f"MXL_DOMAIN={domain}")
    if mxl is not None:
        try:
            tmpfs = mxl.is_tmpfs(domain)
        except Exception as e:  # pragma: no cover - diagnostic only
            r.warn(f"could not check filesystem type: {e}")
            return
        if tmpfs:
            r.ok("domain is on tmpfs (RAM-backed)")
        elif sys.platform == "darwin":
            r.warn("domain is not on tmpfs; normal on macOS, where there is no /dev/shm. Works, but pages may hit disk")
        else:
            r.warn("domain is not on tmpfs: shared memory will be backed by disk", "use a directory under /dev/shm")


def check_optional(r: Report) -> None:
    r.section("optional")
    if importlib.util.find_spec("numpy"):
        import numpy
        r.ok(f"numpy {numpy.__version__}")
    else:
        r.warn("numpy not installed: no array views, audio helpers or mxl.v210", "pip install numpy")


def main(argv: list[str] | None = None) -> int:
    print(f"py-mxl doctor: Python {platform.python_version()} on {platform.system()} {platform.machine()}"
          f"  ({sys.executable})")
    r = Report()
    pkg_dir, ext = check_install(r)
    mxl = check_import(r, ext)
    check_build_discovery(r, pkg_dir, working=mxl is not None)
    check_domain(r, mxl)
    check_optional(r)
    print()
    if r.failures:
        print(f"{FAIL} {r.failures} problem(s) found")
        return 1
    print(f"{OK} all good")
    return 0


if __name__ == "__main__":
    sys.exit(main())
