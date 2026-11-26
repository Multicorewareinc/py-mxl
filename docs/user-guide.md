# User guide

## Concepts

* **Domain.** A directory, ideally on tmpfs, that holds the flows' shared-memory ring buffers.
  Processes exchange media by opening the same domain.
* **Instance.** One per process per domain: `mxl.Instance(path)`, or `mxl.Instance()` to use
  `$MXL_DOMAIN`. Closing it, or leaving its `with` block, releases every reader, writer and sync
  group created from it.
* **Flow.** Described by an NMOS-style JSON *flow definition* with a UUID. *Discrete* flows (video,
  data) are sequences of grains. *Continuous* flows (audio) are per-channel sample rings.
* **Index = TAI time × rate.** `rate.current_index()` is "now". Every process gets the same index
  for the same instant, so writers and readers line up without a handshake.
* **Writer.** Exactly one per flow. A processing step publishes a *new* flow (new id,
  `parents=[input]`) at the same index as its input. It never writes into the input.
* **Reader.** Any number per flow, and passive. Grains are zero-copy views that stay valid until
  the writer laps the slot (`grain_count` grains later). Copy anything you want to keep.

## Video and data (discrete flows)

```python
import mxl

with mxl.Instance() as inst:
    src_def = inst.flow_def(src_id)
    rd = inst.reader(src_id)
    wr = inst.writer(mxl.flowdef.derive(src_def, label="My filter", group="MyFilter"))

    for g in rd.grains(stall_timeout=5.0):
        with wr.grain(g.index) as out:        # commits on clean exit, cancels on exception
            out.copy_from(g)                  # payload + flags at C speed
            process(out.array("<u4"))         # writable numpy view
```

| Call | Notes |
| --- | --- |
| `rd.get(i, timeout_ns=None, min_valid_slices=None)` | Blocking read. Raises `TooEarly`, `TooLate`, `StaleGrain`, `FlowInvalid` |
| `rd.get_nowait(i)` | Non-blocking read |
| `rd.grains(start="head" \| "now" \| int, stall_timeout=5, stop=Event, resync="head")` | Iterator with automatic recovery. `rd.stats` counts the events |
| `rd.head_index`, `rd.info()`, `rd.runtime()` | Runtime state (`head_index` is `None` until something is written) |
| `rd.may_be_overwritten(i)` | Call after processing a zero-copy grain to detect a torn read |
| `wr.grain(i)` / `wr.open_grain(i)` | Writable grain. `g.commit(n)` publishes `n` slices progressively; `g.commit()` completes it |
| `wr.write_grain(i, data, invalid=False)` | Copy bytes in and commit |
| `g.invalid`, `g.flags`, `g.valid_slices` | Grain header (propagates `MXL_GRAIN_FLAG_INVALID`) |

### What `grains()` recovers from

| Event | Behaviour |
| --- | --- |
| `TOO_LATE` / stale slot | Skip ahead to the latest committed grain (`resync="head"`) or the clock (`resync="now"`) |
| `TOO_EARLY` | Keep waiting, then raise `WriterStalled` after `stall_timeout` seconds with no data (`None` waits forever) |
| `FLOW_INVALID` (writer recreated the flow) | Reopen the reader and resync |

### Partial grains (slices)

Writers can publish a grain line by line: `g.commit(n)` makes the first `n` slices visible. Readers
that want to start early pass `min_valid_slices` to `rd.get()`, and check `g.valid_slices`.

### v210 helpers

`mxl.v210` has numpy helpers for packed 10-bit 4:2:2 video: `view`, `unpack` / `pack`,
`to_rgb8`, `fill_box`, `draw_rect`, `to_pairs` / `from_pairs`, `rgb_to_ycbcr10`, and a fast
1/3-scale BGR preview (`to_bgr8_third`). `fill_box` and `draw_rect` work directly on the packed
words, with no unpack/repack.

## Audio (continuous flows)

Sample ranges are addressed by their **end** index, which is exclusive: `samples(index, count)`
covers samples `[index - count, index)` on every channel. Samples are float32, and a range may wrap
around the ring.

```python
fdef = mxl.flowdef.audio_float32(channels=2, label="Tone", sample_rate=48000)
with inst.writer(fdef) as wr:
    end = wr.rate.current_index()
    wr.write_samples(end, block)          # block: (channels, count) float32

with inst.reader(audio_id) as rd:
    for s in rd.sample_batches(480):      # 10 ms batches with recovery
        a = s.to_array()                  # (channels, 480) copy
        left = s.views(0)                 # zero-copy: 1 or 2 numpy fragments
```

Writers must move forward, so each range starts at or after the previous end. A single write can
be at most `wr.max_write_samples` samples (half the ring). Readers can reach back half the ring.

## Several flows at once

A sync group waits until all of its readers have data for one instant:

```python
with inst.sync_group([rd_video, rd_audio]) as sg:
    sg.wait_for_index(i, rd_video.rate, timeout_ns=40_000_000)
```

`mxl.open_readers(inst, ids)` opens several readers in one go.

## Errors

Every libmxl failure raises a subclass of `mxl.MxlError`, which carries `.status` and
`.status_name`:

| Exception | Also a | Raised when |
| --- | --- | --- |
| `FlowNotFound` | `LookupError` | No flow with that id in the domain |
| `TooLate` | | The index was already overwritten |
| `StaleGrain` | `TooLate` | The slot was reused while you were reading it |
| `TooEarly` | | The index hasn't been written yet (the wait timed out) |
| `Timeout` | `TimeoutError` | A blocking call timed out |
| `InvalidArgument` | `ValueError` | Bad argument, e.g. a malformed flow definition |
| `Conflict` | | Conflicting state, e.g. a flow with the same id but a different definition |
| `PermissionDenied` | `PermissionError` | The flow's files aren't accessible |
| `FlowInvalid` | | The writer recreated the flow. Call `reader.reopen()`; the iterators do it for you |
| `InvalidHandle` | | The reader or writer handle isn't valid for this operation |

The Python layer raises two more: `WriterStalled` (a `TimeoutError`, from the iterators) and
`ClosedError` (you used an object after closing it).

## Threading and lifetime

* Every libmxl call releases the GIL, so blocking reads don't stall other threads.
* Don't share one Reader or Writer between threads. Open one per thread; they're cheap.
* `grain.data` and `samples.views()` raise `ClosedError` once their owner is closed. But a
  memoryview or ndarray you already hold can't be revoked, so don't use it after closing.

## Versions

```python
mxl.__version__          # py-mxl version
mxl.libmxl_version()     # VersionInfo of the libmxl loaded at runtime
mxl.HEADER_VERSION       # libmxl headers py-mxl was compiled against
```
