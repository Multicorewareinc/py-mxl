# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
import os
import shutil
import tempfile
import uuid

import pytest

import mxl


@pytest.fixture
def domain():
    base = "/dev/shm" if os.path.isdir("/dev/shm") else None
    d = tempfile.mkdtemp(prefix="pymxl-test-", dir=base)
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def inst(domain):
    with mxl.Instance(domain) as i:
        yield i


@pytest.fixture
def video_def():
    # small frame keeps the ring buffer tiny; width multiple of 6 for v210
    return mxl.flowdef.video_v210(width=192, height=108, rate=(50, 1), label="pytest video",
                                  flow_id=uuid.uuid4())


@pytest.fixture
def audio_def():
    return mxl.flowdef.audio_float32(channels=2, label="pytest audio", flow_id=uuid.uuid4())
