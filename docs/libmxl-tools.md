# Using the libmxl GStreamer tools with py-mxl

libmxl ships command-line tools that read and write MXL flows through GStreamer. They work on the
same domain as py-mxl, so you can mix them freely: a GStreamer source feeding a Python filter, or
a Python writer shown in a GStreamer window.

| Tool | Does |
| --- | --- |
| `mxl-gst-testsrc` | **Writes** a test pattern (video) and/or tones (audio) into flows you describe in JSON |
| `mxl-gst-sink` | **Reads** a video and/or audio flow and plays it (`autovideosink` / `autoaudiosink`) |
| `mxl-gst-looping-filesrc` | **Writes** video and audio decoded from an MPEG-TS file, looping forever |
| `mxl-info` | Lists the flows in a domain, or prints one flow's details |

## 1. Build libmxl with the tools

Install GStreamer's development files and the plugins the tools use, then run the install script
with `--with-tools`:

```bash
# Debian/Ubuntu (libunwind-dev and libdw-dev: Ubuntu 24.04's gstreamer-1.0.pc needs them, but
# libgstreamer1.0-dev doesn't pull them in)
sudo apt install libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev libunwind-dev libdw-dev \
    gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav gstreamer1.0-x
# macOS
brew install gstreamer

scripts/install-libmxl.sh --with-tools          # Ubuntu 22.04: CC=gcc-12 CXX=g++-12 scripts/install-libmxl.sh --with-tools
```

If you already installed libmxl without the tools, run the same command again. vcpkg reuses the
dependencies it already built, so only the tools are compiled.

`--with-tools` also builds the `looping_filesrc` GStreamer plugin that `mxl-gst-looping-filesrc`
needs. It also works around two upstream gaps you'd otherwise hit:

* the installed `mxl-gst-*` binaries have no run path to libmxl, and fail at startup with
  `libmxl.so.1: cannot open shared object file` (Linux) or `Library not loaded: @rpath/libmxl.1.dylib` (macOS)
* in v1.1.x, the plugin doesn't compile when GStreamer isn't under `/usr/include` (e.g. Homebrew)

At the end, the script prints two lines to add to your shell (and to `~/.bashrc` to keep them):

```bash
export PATH="$HOME/.local/mxl/bin:$PATH"
export GST_PLUGIN_PATH="$HOME/.local/mxl/lib/gstreamer-1.0${GST_PLUGIN_PATH:+:$GST_PLUGIN_PATH}"
```

Check it worked:

```bash
mxl-gst-testsrc --help | head -3
gst-inspect-1.0 looping_filesrc | head -5      # "looping-filesrc ... Like filesrc but will loop the input content"
```

Every command below assumes the same domain for the tools and for py-mxl:

```bash
mkdir -p /dev/shm/mxl && export MXL_DOMAIN=/dev/shm/mxl      # macOS: export MXL_DOMAIN="$TMPDIR/mxl"
```

The tools take the domain as `-d "$MXL_DOMAIN"`, and py-mxl reads `$MXL_DOMAIN`.

## 2. GStreamer test source → py-mxl

`mxl-gst-testsrc` needs a JSON flow definition for each flow it writes. Let py-mxl generate them,
so the ids are ones you choose:

```bash
python - <<'EOF'
import json, mxl
json.dump(mxl.flowdef.video_v210(width=1280, height=720, rate=(50, 1), label="GStreamer test video",
                                 flow_id="5fbec3b1-1b0f-417d-9059-8b94a47197ed"), open("video.json", "w"), indent=2)
json.dump(mxl.flowdef.audio_float32(channels=2, label="GStreamer test audio",
                                    flow_id="b3bb5be7-9fe9-4324-a5bb-4c70e1084449"), open("audio.json", "w"), indent=2)
EOF
```

libmxl's source tree also has ready-made ones in `~/.cache/py-mxl/mxl-src/lib/tests/data/`
(`v210_flow.json`, `audio_flow.json`).

```bash
# terminal 1: GStreamer writes video + audio
mxl-gst-testsrc -d "$MXL_DOMAIN" -v video.json -a audio.json

# terminal 2: py-mxl reads them
python examples/list_flows.py
python examples/reader.py      5fbec3b1-1b0f-417d-9059-8b94a47197ed
python examples/audio_meter.py b3bb5be7-9fe9-4324-a5bb-4c70e1084449
python examples/snapshot.py    5fbec3b1-1b0f-417d-9059-8b94a47197ed frame.png
```

Useful options: `-p ball` (or any [`videotestsrc` pattern](https://gstreamer.freedesktop.org/documentation/videotestsrc/index.html#GstVideoTestSrcPattern)),
`-t "my text"` for the overlay, and `-g <name>` for the group hint. The tool **replaces** the
flow's group-hint tag with `-g`, which defaults to `mxl-gst-testsrc-group`.

## 3. py-mxl → GStreamer sink

```bash
# terminal 1: py-mxl writes video and audio
python examples/video_testsrc.py &          # video 77777777-...
python examples/audio_tone.py               # audio 66666666-...

# terminal 2: GStreamer plays them
mxl-gst-sink -d "$MXL_DOMAIN" -v 77777777-7777-7777-7777-777777777777 -a 66666666-6666-6666-6666-666666666666
```

The sink shows v210 video and float32 audio. `-l 0 1` picks the audio channels you hear, and
`--read-delay` / `--av-delay` tune latency and lip sync (in nanoseconds).

**On a machine without a display** (e.g. over SSH), `autovideosink` has nowhere to draw:

* forward X11 with `ssh -X user@host`, and the window opens on your local screen; or
* check that the sink receives frames without showing them, by ranking GStreamer's fake sinks
  first:
  ```bash
  GST_PLUGIN_FEATURE_RANK=fakevideosink:MAX,fakeaudiosink:MAX \
    mxl-gst-sink -d "$MXL_DOMAIN" -v 77777777-7777-7777-7777-777777777777
  ```
* or look at a frame with py-mxl instead: `python examples/snapshot.py <flow-id> frame.png`.

## 4. Looping a file into MXL → py-mxl

`mxl-gst-looping-filesrc` decodes an MPEG-TS file and publishes its video (as v210) and audio (as
float32), looping forever. It needs `GST_PLUGIN_PATH` set as in step 1.

No `.ts` file handy? Make a 10-second one (needs `gstreamer1.0-plugins-ugly` for `x264enc` on Ubuntu):

```bash
gst-launch-1.0 -q videotestsrc num-buffers=250 pattern=ball ! video/x-raw,width=1280,height=720,framerate=25/1 \
    ! x264enc tune=zerolatency ! h264parse ! mux. \
  audiotestsrc num-buffers=470 ! audio/x-raw,rate=48000,channels=2 ! avenc_aac ! aacparse ! mux. \
  mpegtsmux name=mux ! filesink location=clip.ts
```

```bash
# terminal 1: loop the file into two flows with ids you choose
mxl-gst-looping-filesrc -d "$MXL_DOMAIN" -i clip.ts \
    --video-id 11111111-1111-1111-1111-111111111111 --audio-id 22222222-2222-2222-2222-222222222222

# terminal 2
python examples/reader.py      11111111-1111-1111-1111-111111111111
python examples/audio_meter.py 22222222-2222-2222-2222-222222222222
```

Without `--video-id` / `--audio-id`, the tool makes up random ids. Use
`python examples/list_flows.py` to find them.

You may see `[ERROR] Unexpected sample index ... drift of 1 samples. Resetting sample index.`
from the tool. That's a one-sample timestamp rounding inside it, which it corrects; the audio
keeps flowing.

## 5. A full chain: GStreamer → Python filter → GStreamer

```bash
mxl-gst-testsrc -d "$MXL_DOMAIN" -v video.json &                         # source  5fbec3b1-...
python examples/video_echo.py 5fbec3b1-1b0f-417d-9059-8b94a47197ed &     # filter → 55555555-...
mxl-gst-sink -d "$MXL_DOMAIN" -v 55555555-5555-5555-5555-555555555555    # shows the filtered video
```

`video_echo.py` copies each grain into a new flow and draws a moving box. Replace its loop body
with your own processing to build a real Python media function.

## Inspecting flows with `mxl-info`

```bash
mxl-info -d "$MXL_DOMAIN" -l                                   # every flow, grouped by group hint
mxl-info -d "$MXL_DOMAIN" -f 5fbec3b1-1b0f-417d-9059-8b94a47197ed   # one flow: rate, head index, latency
watch -n 1 mxl-info -d "$MXL_DOMAIN" -f <flow-id>              # live
```

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Package 'libunwind', required by 'gstreamer-1.0', not found` (Ubuntu 24.04) | GStreamer's `.pc` file needs it but the `-dev` package doesn't depend on it: `sudo apt install libunwind-dev libdw-dev` |
| No `mxl-gst-*` binaries after `--with-tools` | GStreamer development files are missing; libmxl skips these tools silently. The script now stops with the packages to install |
| `libmxl.so.1: cannot open shared object file` / `Library not loaded: @rpath/libmxl.1.dylib` | Tools built by hand, without the run-path fix. Rebuild with `scripts/install-libmxl.sh --with-tools`, or set `LD_LIBRARY_PATH=~/.local/mxl/lib` |
| `no element "looping_filesrc"` | `GST_PLUGIN_PATH` isn't set to `<prefix>/lib/gstreamer-1.0` in this shell |
| `no element "x264enc"` / `"avdec_h264"` | Install `gstreamer1.0-plugins-ugly` / `gstreamer1.0-libav` |
| The sink exits with "Could not open display" or similar | No display; see the headless options in section 3 |
| A Python reader gets `FlowNotFound` for a tool's flow | Different domains. Pass the tool `-d "$MXL_DOMAIN"` in the same shell |

Upstream reference for every option: [libmxl Tools.md](https://github.com/dmf-mxl/mxl/blob/main/docs/Tools.md).
