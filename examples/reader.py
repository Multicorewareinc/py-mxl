# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Follow a live video/data flow and print per-second stats.

    python examples/reader.py <flow-id> [slow_ms]

slow_ms > 0 sleeps after each grain to provoke TOO_LATE (the iterator resyncs).
"""

import sys
import time

import mxl


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    flow_id = sys.argv[1]
    slow_ms = int(sys.argv[2]) if len(sys.argv) > 2 else 0

    with mxl.Instance() as inst, inst.reader(flow_id) as rd:
        c = rd.config
        print(f"libmxl    {mxl.libmxl_version().full}")
        print(f"flow      {c.id}  {c.format.name} @ {c.rate}")
        print(f"grains    {c.grain_count} slots, slice[0] {c.slice_size} bytes")
        per_sec = max(1, round(c.rate.fps))
        try:
            for g in rd.grains():
                if g.index % per_sec == 0:
                    lag = c.rate.current_index() - g.index
                    print(f"idx {g.index}  {g.valid_slices}/{g.total_slices} slices  lag {lag}"
                          f"  head {g.tobytes()[:8].hex()}  {rd.stats}")
                if slow_ms:
                    time.sleep(slow_ms / 1000)
        except KeyboardInterrupt:
            print("\nstopped", rd.stats)


if __name__ == "__main__":
    main()
