# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Trademark and non-affiliation disclaimer in the README and docs, and attribution of the cffi
  declarations to the libmxl headers they are taken from.

- Guide to using libmxl's GStreamer tools (`mxl-gst-testsrc`, `mxl-gst-sink`,
  `mxl-gst-looping-filesrc`, `mxl-info`) together with py-mxl (`docs/libmxl-tools.md`).

### Fixed
- `install-libmxl.sh --with-tools` now also builds the `looping_filesrc` GStreamer plugin, checks
  for GStreamer's development files (libmxl otherwise skips the tools silently), gives the
  `mxl-gst-*` tools a run path to libmxl (upstream sets none, so they failed to start), works
  around v1.1.x's plugin include path outside `/usr/include`, and prints the `PATH` /
  `GST_PLUGIN_PATH` exports to use them. When GStreamer isn't usable it shows pkg-config's own
  reason (e.g. Ubuntu 24.04's missing `libunwind-dev` / `libdw-dev`) and lists those packages.

### Changed
- py-mxl is distributed as source only: install from a checkout or straight from GitHub. The
  release workflow attaches the source archive to a GitHub release, and all install hints point at
  a checkout.
- `install-libmxl.sh` checks the C++ compiler version up front (g++ >= 12 / clang++ >= 14) and
  names the fix, cleans up a build directory left by a failed configure, and prints the failing
  vcpkg dependency's log paths. It also checks for bison and flex, which libmxl v1.1.x needs on
  Linux to build libpcap.
- Short package descriptions (package metadata, docs site, module docstring) no longer say "EBU DMF".

## [0.2.0] - 2026-11-26

First public release.

### Added
- Support for libmxl 1.2 (upstream `main`): builds and passes the full test suite unchanged.
  `DataFormat.EVENT` and `FlowConfig.is_event` identify 1.2 event flows. Reading and writing
  them isn't supported yet.
- `python -m mxl_doctor` / `py-mxl-doctor`: diagnoses the install, the linked libmxl, build-time
  discovery and `MXL_DOMAIN`, and prints a fix for each problem.
- `scripts/install-libmxl.sh`: builds libmxl from source (any tag or branch) with vcpkg and installs
  it to `~/.local/mxl`.
- libmxl discovery now also searches `~/.local/mxl`, `/opt/mxl`, `/usr/local`, `/opt/homebrew` and
  `/usr`, so most installs need no environment variables.
- Build-time check for the minimum supported libmxl (1.1.0).
- `examples/video_testsrc.py`, a live v210 test pattern, so the examples work without any other
  MXL tools.
- Documentation site (`docs/`, MkDocs): installation, user guide, troubleshooting, API reference.
- CI on Linux and macOS against libmxl v1.1.0 and `main`, plus lint (ruff) and type checks (mypy).

### Changed
- Python ≥ 3.10 is required (3.9 is end-of-life).
- pkg-config discovery handles relocated installs whose `libmxl.pc` names a stale prefix.
- The version is defined once, in `mxl/_version.py`.
- A failed import of the compiled extension now points to `mxl_doctor`.

## [0.1.0] - 2026-11-23

Initial packaged version, developed internally (not published).

- pip-installable package (`py-mxl`, import `mxl`); cffi API-mode extension compiled against
  an installed libmxl found via pkg-config, `MXL_PREFIX` or `MXL_INCLUDE_DIR`/`MXL_LIB_DIR`
- runtime ABI check (libmxl major version vs. headers)
- discrete flows: blocking / non-blocking / partial-slice reads, progressive commits,
  grain-info query, recovering `grains()` iterator (TOO_LATE, stale slot, stall, FLOW_INVALID)
- continuous (audio) flows: sample-range read/write with ring-wrap handling, numpy helpers,
  recovering `sample_batches()` iterator
- flow synchronization groups
- typed exception hierarchy, `Status` enum, `FlowConfig` / `RuntimeInfo` / `GrainInfo` dataclasses
- flow definition builders (`mxl.flowdef`) and `mxl.v210` helpers

[Unreleased]: https://github.com/Multicorewareinc/py-mxl/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Multicorewareinc/py-mxl/releases/tag/v0.2.0
