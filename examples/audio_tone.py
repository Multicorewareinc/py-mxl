# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
Publish a live float32 audio flow carrying a sine tone (one frequency per channel).

    python examples/audio_tone.py [flow-id] [channels] [freq_hz]

Writes 10 ms batches aligned to the MXL clock: the batch ending at sample index N
is committed just after N's time, so readers on any process see the same timeline.
"""

import sys

import numpy as np

import mxl

BATCH = 480  # 10 ms at 48 kHz


def main():
    flow_id = sys.argv[1] if len(sys.argv) > 1 else "66666666-6666-6666-6666-666666666666"
    channels = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    freq = float(sys.argv[3]) if len(sys.argv) > 3 else 440.0

    fdef = mxl.flowdef.audio_float32(channels=channels, label="Python tone", group="PyTone", flow_id=flow_id)
    with mxl.Instance() as inst, inst.writer(fdef) as wr:
        rate = wr.rate
        sr = rate.num // rate.den
        gains = 0.25 * np.ones((channels, 1), np.float32)
        freqs = freq * np.arange(1, channels + 1, dtype=np.float64)[:, None]
        end = rate.current_index()
        end -= end % BATCH
        print(f"audio {flow_id}  {channels} ch @ {rate} Hz  tone {freq} Hz  batch {BATCH}")
        try:
            while True:
                end += BATCH
                rate.sleep_until_index(end)  # samples [end-BATCH, end) are now "in the past"
                t = np.arange(end - BATCH, end, dtype=np.float64)[None, :] / sr
                block = (gains * np.sin(2 * np.pi * freqs * t)).astype(np.float32)
                try:
                    wr.write_samples(end, block)
                except mxl.InvalidArgument:  # fell behind by more than half the ring: resync
                    end = rate.current_index()
                    end -= end % BATCH
        except KeyboardInterrupt:
            print("\nstopped")


if __name__ == "__main__":
    main()
