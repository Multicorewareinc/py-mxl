# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Save the latest grain of a live v210 flow as a PNG (needs numpy + Pillow).

    python examples/snapshot.py <flow-id> [out.png]
"""

import sys

from PIL import Image

import mxl
from mxl import v210


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    flow_id, out_png = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "snapshot.png")

    with mxl.Instance() as inst, inst.reader(flow_id) as rd:
        d = inst.flow_def(flow_id)
        width, height = int(d["frame_width"]), int(d["frame_height"])
        head = rd.head_index
        if head is None:
            sys.exit("the writer has never committed a grain to this flow")
        if rd.rate.current_index() - head > rd.config.grain_count:
            sys.exit("head is stale: is the writer still running?")

        g = rd.get(head)
        words = v210.view(g.data, height, rd.config.line_size)  # zero-copy, read-only
        y, cb, cr = v210.unpack(words, width)  # copies out of the ring
        if rd.may_be_overwritten(g.index):
            print("warning: writer lapped this slot during decode; image may be torn")
        Image.fromarray(v210.to_rgb8(y, cb, cr)).save(out_png)
        print(f"grain {g.index}  {width}x{height}  Y {y.min()}..{y.max()}  -> {out_png}")


if __name__ == "__main__":
    main()
