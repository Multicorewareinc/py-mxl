# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Publish a live v210 test pattern (colour bars and a moving box) so the other video
examples have something to read. Needs numpy.

    python examples/video_testsrc.py [flow-id] [WIDTHxHEIGHT] [fps]

Defaults: flow 77777777-7777-7777-7777-777777777777, 1280x720, 50 fps. Each grain is written
at the MXL clock's current index, so readers in any process see the same timeline.
"""

import sys

import numpy as np

import mxl
from mxl import v210

BARS_RGB = [(191, 191, 191), (191, 191, 0), (0, 191, 191), (0, 191, 0),
            (191, 0, 191), (191, 0, 0), (0, 0, 191), (16, 16, 16)]  # 75% SMPTE-style bars
BOX = 96  # multiple of 6 (one v210 block is 6 pixels)


def main():
    flow_id = (sys.argv[1] if len(sys.argv) > 1 else "") or "77777777-7777-7777-7777-777777777777"
    width, height = (int(v) for v in (sys.argv[2] if len(sys.argv) > 2 else "1280x720").split("x"))
    fps = sys.argv[3] if len(sys.argv) > 3 else "50"

    fdef = mxl.flowdef.video_v210(width=width, height=height, rate=fps, label="Python test pattern",
                                  group="PyTestSrc", flow_id=flow_id)
    with mxl.Instance() as inst, inst.writer(fdef) as wr:
        stride, rate = wr.config.line_size, wr.rate

        # Draw the bars once, then copy them into every grain.
        bars = np.zeros((height, stride // 4), np.uint32)
        bar_w = (width // len(BARS_RGB)) // 6 * 6
        for n, rgb in enumerate(BARS_RGB):
            v210.fill_box(bars, n * bar_w, 0, bar_w if n < len(BARS_RGB) - 1 else width - n * bar_w,
                          height, v210.rgb_to_ycbcr10(*rgb))
        white = v210.rgb_to_ycbcr10(235, 235, 235)

        print(f"writing {flow_id}  {width}x{height} @ {rate}  "
              f"({'created' if wr.created else 'reopened'})  - Ctrl+C to stop")
        index = rate.current_index()
        try:
            while True:
                rate.sleep_until_index(index)
                with wr.grain(index) as g:
                    words = v210.view(g.data, height, stride)
                    words[:] = bars
                    x = (index * 6) % (width - BOX)
                    v210.fill_box(words, x, (height - BOX) // 2, BOX, BOX, white)
                if index % max(1, round(rate.fps)) == 0:
                    print(f"idx {index}")
                index += 1
                if rate.current_index() - index > 1:  # fell behind (e.g. suspended): skip ahead
                    index = rate.current_index()
        except KeyboardInterrupt:
            print("\nstopped")


if __name__ == "__main__":
    main()
