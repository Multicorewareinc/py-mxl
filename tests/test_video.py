# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
import threading

import numpy as np
import pytest

import mxl


@pytest.fixture
def flow(inst, video_def):
    w = inst.writer(video_def)
    r = inst.reader(w.flow_id)
    yield w, r
    r.close()
    w.close()


def test_config(flow):
    w, r = flow
    c = r.config
    assert c.format == mxl.DataFormat.VIDEO and c.is_discrete and not c.is_continuous
    assert c.rate == mxl.Rate(50)
    assert c.line_size % 128 == 0 and c.line_size >= 192 // 6 * 16
    assert c.grain_count >= 2
    assert w.config == c
    assert r.head_index is None


def test_roundtrip(flow):
    w, r = flow
    i = w.rate.current_index()
    payload = bytes(range(256)) * 4
    with w.grain(i) as g:
        g.fill(0x11)
        g.write(payload, offset=100)
    assert r.head_index == i
    gr = r.get(i)
    assert gr.index == i and gr.complete and not gr.invalid
    assert gr.size == r.config.line_size * 108
    data = gr.tobytes()
    assert data[:100] == b"\x11" * 100 and data[100:100 + len(payload)] == payload
    assert gr.array().shape == (gr.size,)
    assert not r.may_be_overwritten(i)


def test_reader_grain_is_read_only(flow):
    w, r = flow
    i = w.rate.current_index()
    w.write_grain(i, b"\x01" * 10)
    g = r.get(i)
    with pytest.raises(TypeError):
        g.data[0] = 1
    with pytest.raises(ValueError):
        g.array()[0] = 1
    with pytest.raises(AttributeError):
        g.flags = 1


def test_invalid_flag_propagates(flow):
    w, r = flow
    i = w.rate.current_index()
    w.write_grain(i, b"", invalid=True)
    assert r.get(i).invalid


def test_copy_from(inst, flow, video_def):
    w, r = flow
    i = w.rate.current_index()
    w.write_grain(i, b"\xab" * 64, invalid=True)
    src = r.get(i)
    out_def = mxl.flowdef.derive(video_def, label="copy")
    with inst.writer(out_def) as w2, inst.reader(w2.flow_id) as r2:
        with w2.grain(i) as g:
            g.copy_from(src)
        got = r2.get(i)
        assert got.tobytes() == src.tobytes() and got.invalid


def test_too_early_and_too_late(flow):
    w, r = flow
    i = w.rate.current_index()
    with pytest.raises(mxl.TooEarly):
        r.get(i + 1000, timeout_ns=1_000_000)
    with pytest.raises(mxl.TooEarly):
        r.get_nowait(i + 1000)
    n = r.config.grain_count
    for k in range(n + 2):
        w.write_grain(i + k, b"")
    with pytest.raises(mxl.TooLate):
        r.get(i, timeout_ns=1_000_000)
    assert r.may_be_overwritten(i)
    assert r.get_nowait(i + n + 1).index == i + n + 1


def test_cancel_on_exception(flow):
    w, r = flow
    i = w.rate.current_index()
    with pytest.raises(RuntimeError, match="boom"):
        with w.grain(i) as g:
            g.fill(1)
            raise RuntimeError("boom")
    with pytest.raises(mxl.TooEarly):
        r.get(i, timeout_ns=1_000_000)
    w.write_grain(i, b"ok")  # writer usable again
    assert r.get(i).tobytes()[:2] == b"ok"


def test_one_open_grain_at_a_time(flow):
    w, _ = flow
    i = w.rate.current_index()
    g = w.open_grain(i)
    with pytest.raises(RuntimeError, match="still open"):
        w.open_grain(i + 1)
    g.cancel()
    g2 = w.open_grain(i + 1)
    g2.commit()
    with pytest.raises(RuntimeError):
        g2.write(b"x")


def test_write_overflow(flow):
    w, _ = flow
    with w.grain(w.rate.current_index()) as g:
        with pytest.raises(ValueError):
            g.write(b"x" * (g.size + 1))


def test_partial_grain(flow):
    w, r = flow
    i = w.rate.current_index()
    g = w.open_grain(i)
    half = g.total_slices // 2
    g.write(b"\x22" * (half * r.config.line_size))
    g.commit(half)
    assert not g.done
    part = r.get(i, min_valid_slices=half, timeout_ns=1_000_000)
    assert part.valid_slices == half and not part.complete
    with pytest.raises(mxl.TooEarly):
        r.get(i, timeout_ns=1_000_000)
    g.commit()  # remainder
    assert g.done
    assert r.get(i).complete


def test_slot_info(flow):
    w, _ = flow
    i = w.rate.current_index()
    w.write_grain(i, b"")
    info = w.slot_info(i)
    assert info.index == i and info.valid_slices == info.total_slices


def test_grains_iterator_with_writer_thread(flow):
    w, r = flow
    base = w.rate.current_index()
    n = 20
    stop = threading.Event()

    def produce():
        for k in range(n):
            w.write_grain(base + k, bytes([k]))
            mxl.sleep_ns(2_000_000)

    t = threading.Thread(target=produce)
    seen = []
    t.start()
    try:
        for g in r.grains(start=base, stall_timeout=2.0, stop=stop):
            assert g.tobytes()[0] == g.index - base
            seen.append(g.index)
            if len(seen) == n:
                stop.set()
    finally:
        t.join()
    assert seen == list(range(base, base + n))
    assert r.stats["ok"] == n


def test_grains_resyncs_when_too_late(flow):
    w, r = flow
    base = w.rate.current_index()
    for k in range(r.config.grain_count * 3):
        w.write_grain(base + k, b"")
    it = r.grains(start=base, stall_timeout=0.2)
    g = next(it)
    assert g.index == base + r.config.grain_count * 3 - 1  # resynced to head
    assert r.stats["too_late"] >= 1
    with pytest.raises(mxl.WriterStalled):
        next(it)


def test_wrong_flow_type_calls(flow):
    w, r = flow
    with pytest.raises(TypeError):
        r.samples(1, 1)
    with pytest.raises(TypeError):
        w.open_samples(1, 1)


def test_sync_group(inst, flow):
    w, r = flow
    i = w.rate.current_index()
    w.write_grain(i, b"")
    with inst.sync_group([r]) as sg:
        sg.wait_for_index(i, w.rate, timeout_ns=10_000_000)
        with pytest.raises((mxl.TooEarly, mxl.Timeout)):
            sg.wait_for_index(i + 100, w.rate, timeout_ns=1_000_000)


def test_v210_draw_into_grain(flow):
    from mxl import v210

    w, r = flow
    i = w.rate.current_index()
    with w.grain(i) as g:
        words = v210.view(g.data, 108, w.config.line_size)
        words[:] = v210.solid_block(64, 512, 512)[np.arange(words.shape[1]) % 4]
        v210.fill_box(words, 12, 10, 24, 20)
    y, cb, cr = v210.unpack(v210.view(r.get(i).data, 108, r.config.line_size), 192)
    assert y[15, 20] == v210.RED_709[0] and cb[15, 10] == v210.RED_709[1]
    assert y[0, 0] == 64


def test_v210_pack_unpack_roundtrip():
    from mxl import v210

    rng = np.random.default_rng(0)
    h, wpx, stride = 4, 192, 512
    y = rng.integers(64, 940, (h, wpx), dtype=np.uint16)
    cb = rng.integers(64, 960, (h, wpx // 2), dtype=np.uint16)
    cr = rng.integers(64, 960, (h, wpx // 2), dtype=np.uint16)
    words = v210.pack(y, cb, cr, stride)
    y2, cb2, cr2 = v210.unpack(words, wpx)
    assert (y == y2).all() and (cb == cb2).all() and (cr == cr2).all()
    pairs = v210.to_pairs(words, wpx)
    out = np.zeros_like(words)
    v210.from_pairs(pairs, out)
    assert (out == words).all()
