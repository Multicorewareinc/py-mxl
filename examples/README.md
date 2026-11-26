# Examples

Small, self-contained scripts. Every one uses `$MXL_DOMAIN`, so set it in each terminal you use.

```bash
pip install ".[examples]"             # inside the py-mxl checkout: numpy + Pillow
mkdir -p /dev/shm/mxl && export MXL_DOMAIN=/dev/shm/mxl     # macOS: export MXL_DOMAIN="$TMPDIR/mxl"
```

| Script | Does | Needs |
| --- | --- | --- |
| `video_testsrc.py` | **Writes** a live v210 test pattern (bars and a moving box) | numpy |
| `reader.py` | Follows a video/data flow and prints per-second stats. Pass `slow_ms` to provoke and watch recovery | – |
| `video_echo.py` | A filter: copies each grain into a new flow and draws a box | numpy |
| `snapshot.py` | Saves the latest grain of a v210 flow as a PNG | numpy, Pillow |
| `audio_tone.py` | **Writes** a live float32 sine-tone audio flow | numpy |
| `audio_meter.py` | Prints per-channel RMS / peak in dBFS of an audio flow | numpy |
| `list_flows.py` | Lists every flow in the domain with format, rate and lag | – |

## Try it: video

```bash
# terminal 1: source (default id 77777777-..., 1280x720 @ 50 fps)
python examples/video_testsrc.py

# terminal 2: watch it, then slow the reader down to see TOO_LATE recovery
python examples/reader.py 77777777-7777-7777-7777-777777777777
python examples/reader.py 77777777-7777-7777-7777-777777777777 40

# terminal 3: a filter publishing flow 55555555-..., and a snapshot of its output
python examples/video_echo.py 77777777-7777-7777-7777-777777777777
python examples/snapshot.py 55555555-5555-5555-5555-555555555555 echo.png

# anywhere: what's in the domain?
python examples/list_flows.py
```

`video_testsrc.py [flow-id] [WIDTHxHEIGHT] [fps]` takes other sizes and rates, e.g.
`python examples/video_testsrc.py "" 1920x1080 30000/1001` (an empty id keeps the default).

## Try it: audio

```bash
python examples/audio_tone.py                                     # terminal 1: id 66666666-..., 2 ch, 440 Hz
python examples/audio_meter.py 66666666-6666-6666-6666-666666666666 # terminal 2
```

## With the libmxl tools

The examples interoperate with every other MXL application on the same domain. To feed them from
GStreamer (`mxl-gst-testsrc`, `mxl-gst-looping-filesrc`) or show their output in a GStreamer window
(`mxl-gst-sink`), build libmxl with `scripts/install-libmxl.sh --with-tools` and follow
[the tools guide](https://github.com/Multicorewareinc/py-mxl/blob/main/docs/libmxl-tools.md).
