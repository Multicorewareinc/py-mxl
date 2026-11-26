# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Read a live audio flow and print per-channel RMS / peak in dBFS every 100 ms.

    python examples/audio_meter.py <flow-id>
"""

import sys

import numpy as np

import mxl

BATCH = 4800  # 100 ms at 48 kHz


def dbfs(x):
    return 20 * np.log10(np.maximum(x, 1e-9))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    with mxl.Instance() as inst, inst.reader(sys.argv[1]) as rd:
        c = rd.config
        print(f"audio {c.id}  {c.channel_count} ch @ {c.rate}  ring {c.buffer_length} samples")
        try:
            for s in rd.sample_batches(min(BATCH, rd.max_read_samples)):
                a = s.to_array()  # (channels, count) copy out of the ring
                rms = dbfs(np.sqrt(np.mean(a * a, axis=1)))
                peak = dbfs(np.max(np.abs(a), axis=1))
                bars = "  ".join(f"ch{i}: rms {r:6.1f} peak {p:6.1f}" for i, (r, p) in enumerate(zip(rms, peak, strict=True)))
                print(f"[{s.start_index}, {s.index})  {bars}")
        except KeyboardInterrupt:
            print("\nstopped", rd.stats)


if __name__ == "__main__":
    main()
