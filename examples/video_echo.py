# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Video echo: copy each v210 grain of a source flow into a new flow at the same index
and draw an index-driven red box.

    python examples/video_echo.py <source-flow-id> [output-flow-id]
"""

import sys
import time

import mxl
from mxl import v210

BOX = 120  # multiple of 6 (v210 block)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src_id = sys.argv[1]
    out_id = (
        sys.argv[2] if len(sys.argv) > 2 else "55555555-5555-5555-5555-555555555555"
    )

    with mxl.Instance() as inst:
        src_def = inst.flow_def(src_id)
        w, h = int(src_def["frame_width"]), int(src_def["frame_height"])
        rd = inst.reader(src_id)
        wr = inst.writer(
            mxl.flowdef.derive(
                src_def, label="Python video echo", group="PyEcho", flow_id=out_id
            )
        )
        stride, rate = rd.config.line_size, rd.config.rate
        assert wr.config.line_size == stride
        print(
            f"{src_id[:8]}... -> {out_id[:8]}...  {w}x{h} @ {rate}  ({'created' if wr.created else 'reopened'})"
        )

        try:
            for g in rd.grains():
                t0 = time.perf_counter()
                with wr.grain(g.index) as out:  # commit on exit, cancel on error
                    out.copy_from(g)  # payload + flags at C speed
                    words = v210.view(out.data, h, stride)
                    v210.fill_box(
                        words, (g.index * 12) % (w - BOX), (h - BOX) // 2, BOX, BOX
                    )
                if g.index % max(1, round(rate.fps)) == 0:
                    print(
                        f"idx {g.index}  work {(time.perf_counter() - t0) * 1e3:.2f} ms"
                        f"  lag {rate.current_index() - g.index}  {rd.stats}"
                    )
        except KeyboardInterrupt:
            print("\nstopped", rd.stats)


if __name__ == "__main__":
    main()
