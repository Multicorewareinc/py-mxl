# Contributing to py-mxl

Thanks for helping! Bug reports, docs fixes and pull requests are all welcome.

## Reporting bugs

Open an issue using the bug report template, and include the output of `python -m mxl_doctor`.
It answers most of the questions we'd otherwise ask (OS, Python, libmxl version and location).

Security problems: please follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Development setup

```bash
scripts/install-libmxl.sh                   # libmxl into ~/.local/mxl (add --ref main for 1.2-dev)
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m mxl_doctor
```

The compiled extension is built during `pip install -e`. Re-run that command whenever you change
`src/mxl/_ffi_build.py` or switch libmxl versions; add `--no-cache-dir` when switching libmxl.

## Before you open a pull request

```bash
ruff check .                                 # lint
mypy                                         # type check
pytest                                       # all tests; they use throwaway domains
mkdocs build --strict                        # if you touched docs/ or docstrings
```

CI runs all of this on Linux and macOS, against libmxl `v1.1.0` and upstream `main`.

Guidelines:

* **Keep the binding thin.** Python-side behaviour like recovery and helpers is welcome, but
  libmxl semantics shouldn't be reinterpreted.
* **Support every libmxl version in the compatibility table.** If you bind an API that only
  exists in newer libmxl, add it to the cdef conditionally on the header version, and keep
  building against the oldest supported release.
* **Add a test for each fix or feature.** Tests run on real domains in `/dev/shm` or `$TMPDIR`,
  and there are no mocks of libmxl.
* **Update `CHANGELOG.md`** under *Unreleased*.
* Add an SPDX header to new files:
  ```python
  # SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
  # SPDX-License-Identifier: Apache-2.0
  ```

By contributing, you agree that your contributions are licensed under the
[Apache License 2.0](LICENSE).

## Supporting a new libmxl release

1. Run `scripts/install-libmxl.sh --ref <new-tag> --prefix /tmp/mxl-new`, then
   `MXL_PREFIX=/tmp/mxl-new pip install -e ".[dev]" --no-cache-dir && pytest`.
2. Diff the public headers to find new API:
   `git -C ~/.cache/py-mxl/mxl-src diff <old-tag> <new-tag> -- lib/include`.
3. Add the new tag to the CI matrix (`.github/workflows/ci.yml`) and update the compatibility
   table in `README.md`.

## Releasing (maintainers)

py-mxl ships as a **source distribution only**. It has to be compiled against the user's libmxl,
so there are no binary wheels.

1. Bump `src/mxl/_version.py`, then move the *Unreleased* changelog entries under the new version.
2. Merge to `main`, tag `vX.Y.Z` and push the tag.
3. The `release` workflow builds the sdist, checks it with `twine`, and publishes to PyPI through
   [trusted publishing](https://docs.pypi.org/trusted-publishers/). One-time setup: add this
   repository and the `release.yml` workflow as a trusted publisher of `py-mxl` on PyPI, in the
   `pypi` environment.
