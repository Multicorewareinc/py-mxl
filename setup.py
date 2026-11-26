# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
# Metadata lives in pyproject.toml; this file only wires in the cffi extension build.
from setuptools import setup

setup(cffi_modules=["src/mxl/_ffi_build.py:ffibuilder"])
