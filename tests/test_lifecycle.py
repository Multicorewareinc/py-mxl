# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
import gc
import subprocess
import sys
import textwrap
import threading
import time
import uuid

import pytest

import mxl


def small_video(label, flow_id=None):
    return mxl.flowdef.video_v210(width=192, height=108, rate=50, label=label, flow_id=flow_id)


def test_gc_without_close(domain):
    inst = mxl.Instance(domain)
    w = inst.writer(small_video("gc"))
    r = inst.reader(w.flow_id)
    del inst
    gc.collect()
    assert not r._inst.closed  # children keep the instance alive
    del w, r
    gc.collect()


def test_flow_invalid_after_writer_restart(domain):
    d = small_video("restart")
    with mxl.Instance(domain) as inst:
        w = inst.writer(d)
        r = inst.reader(w.flow_id)
        i = w.rate.current_index()
        w.write_grain(i, b"a")
        w.close()
        inst.collect_garbage()  # flow deleted: no writer holds it
        w2 = inst.writer(d)
        assert w2.created
        w2.write_grain(i + 1, b"b")
        with pytest.raises(mxl.FlowInvalid):
            r.get(i + 1, timeout_ns=5_000_000)
        g = next(r.grains(start=i + 1, stall_timeout=0.5))  # iterator reopens transparently
        assert g.tobytes()[:1] == b"b" and r.stats["reopened"] == 1


def test_cross_process(domain):
    fid = str(uuid.uuid4())
    code = textwrap.dedent(f"""
        import mxl
        with mxl.Instance({domain!r}) as inst:
            w = inst.writer(mxl.flowdef.video_v210(width=192, height=108, rate=50, label="p", flow_id={fid!r}))
            b = w.rate.current_index()
            print(b, flush=True)
            for k in range(10):
                w.write_grain(b + k, bytes([k]))
                w.rate.sleep_until_index(b + k + 1)
    """)
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        base = int(p.stdout.readline())
        with mxl.Instance(domain) as inst, inst.reader(fid) as r:
            got = []
            for g in r.grains(start=base, stall_timeout=2.0):
                got.append(g.tobytes()[0])
                if len(got) == 10:
                    break
    finally:
        p.wait(timeout=10)
    assert got == list(range(10))


def test_blocking_read_releases_gil(inst):
    w = inst.writer(small_video("gil"))
    r = inst.reader(w.flow_id)
    i = w.rate.current_index() + 1000
    done = threading.Event()

    def block():
        with pytest.raises(mxl.TooEarly):
            r.get(i, timeout_ns=300_000_000)
        done.set()

    t = threading.Thread(target=block)
    t.start()
    t0, n = time.monotonic(), 0
    while not done.is_set() and time.monotonic() - t0 < 2:
        n += 1  # the main thread keeps running while the reader blocks in C
    t.join()
    assert n > 1000


def test_closed_grain_access(inst):
    w = inst.writer(small_video("closed"))
    r = inst.reader(w.flow_id)
    i = w.rate.current_index()
    w.write_grain(i, b"x")
    g = r.get(i)
    r.close()
    with pytest.raises(mxl.ClosedError):
        g.data
    with pytest.raises(mxl.ClosedError):
        r.get(i)


def test_writer_close_cancels_open_grain(inst):
    w = inst.writer(small_video("cancel"))
    r = inst.reader(w.flow_id)
    i = w.rate.current_index()
    w.open_grain(i)
    w.close()
    # nothing was published; libmxl may also report the released flow as invalid
    with pytest.raises((mxl.TooEarly, mxl.FlowInvalid)):
        r.get(i, timeout_ns=1_000_000)
