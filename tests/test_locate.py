# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""Build-time libmxl discovery (mxl/_locate.py), tested against fake install prefixes."""

import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest

import mxl

_spec = importlib.util.spec_from_file_location("_mxl_locate_test", Path(mxl.__file__).with_name("_locate.py"))
locate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = locate
_spec.loader.exec_module(locate)

LIB = "libmxl.dylib" if sys.platform == "darwin" else "libmxl.so"


def fake_prefix(root: Path, version=(1, 2, 3), with_version_h=True, libdir="lib") -> Path:
    (root / "include" / "mxl").mkdir(parents=True)
    (root / "include" / "mxl" / "mxl.h").write_text("/* fake */\n")
    if with_version_h:
        major, minor, patch = version
        (root / "include" / "mxl" / "version.h").write_text(
            f"#define MXL_VERSION_MAJOR {major}\n#define MXL_VERSION_MINOR {minor}\n"
            f"#define MXL_VERSION_PATCH {patch}\n"
        )
    (root / libdir).mkdir()
    (root / libdir / LIB).write_text("")
    return root


@pytest.fixture
def no_defaults(monkeypatch, tmp_path):
    """Isolate from any real libmxl on this machine (default prefixes, pkg-config)."""
    monkeypatch.setattr(locate, "DEFAULT_PREFIXES", ())
    monkeypatch.setenv("PKG_CONFIG_PATH", str(tmp_path / "no-pc"))
    monkeypatch.setenv("PKG_CONFIG_LIBDIR", str(tmp_path / "no-pc"))


def test_prefix(tmp_path, no_defaults):
    p = fake_prefix(tmp_path / "mxl", libdir="lib64")
    found = locate.find_libmxl({"MXL_PREFIX": str(p)})
    assert found.include_dirs == [str(p / "include")]
    assert found.library_dirs == [str(p / "lib64")]
    assert found.version == (1, 2, 3)
    assert found.source.startswith("MXL_PREFIX")


def test_explicit_dirs_take_precedence(tmp_path, no_defaults):
    a, b = fake_prefix(tmp_path / "a"), fake_prefix(tmp_path / "b", version=(1, 1, 0))
    found = locate.find_libmxl({
        "MXL_INCLUDE_DIR": str(b / "include"), "MXL_LIB_DIR": str(b / "lib"), "MXL_PREFIX": str(a),
    })
    assert found.version == (1, 1, 0)


def test_missing_version_h_explains_build_tree(tmp_path, no_defaults):
    p = fake_prefix(tmp_path / "src", with_version_h=False)
    with pytest.raises(locate.LibmxlNotFound, match="version.h"):
        locate.find_libmxl({"MXL_PREFIX": str(p)})


def test_explicit_bad_location_does_not_fall_back(tmp_path, monkeypatch):
    good = fake_prefix(tmp_path / "good")
    monkeypatch.setattr(locate, "DEFAULT_PREFIXES", (str(good),))
    with pytest.raises(locate.LibmxlNotFound, match="MXL_PREFIX"):
        locate.find_libmxl({"MXL_PREFIX": str(tmp_path / "typo")})


def test_default_prefix_needs_no_variables(tmp_path, no_defaults, monkeypatch):
    p = fake_prefix(tmp_path / "home-local-mxl")
    monkeypatch.setattr(locate, "DEFAULT_PREFIXES", (str(tmp_path / "empty"), str(p)))
    found = locate.find_libmxl({})
    assert found.include_dirs == [str(p / "include")]


def test_not_found_lists_everything_tried(no_defaults):
    with pytest.raises(locate.LibmxlNotFound) as e:
        locate.find_libmxl({})
    assert "pkg-config" in str(e.value) and "MXL_PREFIX" in str(e.value)


@pytest.mark.skipif(not (shutil.which("pkg-config") or shutil.which("pkgconf")), reason="needs pkg-config")
def test_pkg_config_with_stale_prefix(tmp_path, no_defaults, monkeypatch):
    # what `cmake --install --prefix X` leaves behind: a .pc naming the configure-time prefix
    p = fake_prefix(tmp_path / "moved")
    pcdir = p / "lib" / "pkgconfig"
    pcdir.mkdir()
    (pcdir / "libmxl.pc").write_text(
        "prefix=/nonexistent/install\nlibdir=${prefix}/lib\nincludedir=${prefix}/include\n\n"
        "Name: libmxl\nDescription: fake\nVersion: 1.2.3\nLibs: -L${libdir} -lmxl\nCflags: -I${includedir}\n"
    )
    monkeypatch.setenv("PKG_CONFIG_PATH", str(pcdir))
    monkeypatch.setenv("PKG_CONFIG_LIBDIR", str(pcdir))
    found = locate.find_libmxl(dict(os.environ, MXL_PREFIX="", MXL_INCLUDE_DIR="", MXL_LIB_DIR=""))
    assert found.source == "pkg-config"
    assert os.path.realpath(found.include_dirs[0]) == os.path.realpath(p / "include")
    assert any("does not exist" in n for n in found.notes)


def test_event_format_known():
    assert mxl.DataFormat.EVENT == 4
    if hasattr(mxl.lib, "MXL_DATA_FORMAT_EVENT"):  # only when bound against >= 1.2 headers
        assert mxl.lib.MXL_DATA_FORMAT_EVENT == mxl.DataFormat.EVENT
