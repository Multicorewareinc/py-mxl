# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
import threading

import numpy as np
import pytest

import mxl


@pytest.fixture
def flow(inst, audio_def):
    w = inst.writer(audio_def)
    r = inst.reader(w.flow_id)
    yield w, r
    r.close()
    w.close()


def tone(start, n, ch, freq=1000.0, sr=48000):
    t = (np.arange(start, start + n) / sr).astype(np.float64)
    return np.stack([np.sin(2 * np.pi * freq * (c + 1) * t) for c in range(ch)]).astype(np.float32)


def test_config(flow):
    w, r = flow
    c = r.config
    assert c.format == mxl.DataFormat.AUDIO and c.is_continuous
    assert c.channel_count == 2 and c.buffer_length > 0
    assert c.rate == mxl.Rate(48000)
    assert w.max_write_samples == c.buffer_length // 2
    assert r.max_read_samples > 0
    with pytest.raises(AttributeError):
        c.slice_size


def test_roundtrip_across_wrap(flow):
    w, r = flow
    L = r.config.buffer_length
    batch = 480
    end = w.rate.current_index()
    end -= end % batch
    count = 1000
    # write past at least two ring wraps, stopping just after a wrap point so a
    # range straddling it is still inside the readable window (last L/2 samples)
    wraps = 0
    while True:
        end += batch
        w.write_samples(end, tone(end - batch, batch, 2))
        if (end - batch) // L != end // L:
            wraps += 1
        if wraps >= 2 and end % L >= count // 2:
            break
    assert r.head_index == end
    wrap_end = end - end % L + count // 2
    s = r.samples(wrap_end, count)
    assert s.start_index == wrap_end - count and s.channels == 2 and s.word_size == 4
    assert len(s.fragments(0)) == 2  # really wrapped
    np.testing.assert_array_equal(s.to_array(), tone(wrap_end - count, count, 2))
    np.testing.assert_array_equal(s.channel(1), tone(wrap_end - count, count, 2)[1])


def test_read_only_views(flow):
    w, r = flow
    end = w.rate.current_index()
    w.write_samples(end, np.zeros((2, 64), np.float32))
    s = r.samples(end, 64)
    with pytest.raises(ValueError):
        s.views(0)[0][0] = 1.0


def test_too_early_too_late(flow):
    w, r = flow
    L = r.config.buffer_length
    end = w.rate.current_index()
    w.write_samples(end, np.zeros((2, 480), np.float32))
    with pytest.raises(mxl.TooEarly):
        r.samples(end + 480, 480, timeout_ns=1_000_000)
    with pytest.raises(mxl.TooEarly):
        r.samples_nowait(end + 480, 480)
    for k in range(1, L // 480 + 2):
        w.write_samples(end + 480 * k, np.zeros((2, 480), np.float32))
    with pytest.raises(mxl.TooLate):
        r.samples(end, 480)
    assert r.may_be_overwritten(end, 480)


def test_writer_must_move_forward(flow):
    w, _ = flow
    end = w.rate.current_index()
    w.write_samples(end, np.zeros((2, 100), np.float32))
    with pytest.raises(mxl.InvalidArgument):
        w.open_samples(end - 50, 100)
    with pytest.raises(mxl.InvalidArgument):
        w.open_samples(end + 100, w.max_write_samples + 1)


def test_context_manager_and_cancel(flow):
    w, r = flow
    end = w.rate.current_index()
    with w.samples(end, 32) as s:
        s.write(np.full(32, 0.5, np.float32))  # mono broadcast to both channels
    np.testing.assert_array_equal(r.samples(end, 32).to_array(), np.full((2, 32), 0.5, np.float32))
    with pytest.raises(KeyError):
        with w.samples(end + 32, 32) as s:
            s.silence()
            raise KeyError
    assert r.head_index == end
    with pytest.raises(ValueError):
        with w.samples(end + 32, 32) as s:
            s.write(np.zeros((3, 32)))
    with w.samples(end + 64, 64) as s:
        s.write_channel(0, np.ones(64))
        s.write_channel(1, -np.ones(64))
    a = r.samples(end + 64, 64).to_array()
    assert (a[0] == 1).all() and (a[1] == -1).all()


def test_sample_batches_iterator(flow):
    w, r = flow
    batch = 240
    base = w.rate.current_index()
    base -= base % batch
    n = 15
    stop = threading.Event()

    def produce():
        for k in range(1, n + 1):
            w.write_samples(base + k * batch, tone(base + (k - 1) * batch, batch, 2))
            mxl.sleep_ns(1_000_000)

    t = threading.Thread(target=produce)
    got = []
    t.start()
    try:
        for s in r.sample_batches(batch, start=base + batch, stall_timeout=2.0, stop=stop):
            got.append(s.to_array())
            if len(got) == n:
                stop.set()
    finally:
        t.join()
    np.testing.assert_array_equal(np.concatenate(got, axis=1), tone(base, n * batch, 2))


def test_wrong_flow_type_calls(flow):
    w, r = flow
    with pytest.raises(TypeError):
        r.get(1)
    with pytest.raises(TypeError):
        w.open_grain(1)
