# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""
v210 helpers (numpy; install with `pip install py-mxl[numpy]`). v210 = 10-bit 4:2:2, 6 pixels packed into 16 bytes
(4 little-endian uint32 words, 3 x 10-bit components per word, top 2 bits unused).

Component order across one 4-word block:
    w0: Cb0 Y0  Cr0
    w1: Y1  Cb1 Y2
    w2: Cr1 Y3  Cb2
    w3: Y4  Cr2 Y5
Each line is padded to a multiple of 128 bytes -> stride = sliceSizes[0].
"""

import numpy as np

Y_IDX = np.array([1, 3, 5, 7, 9, 11])  # positions inside a 12-component block
CB_IDX = np.array([0, 4, 8])
CR_IDX = np.array([2, 6, 10])


def view(buf, height, stride):
    """Zero-copy (height, stride/4) uint32 view over a grain buffer."""
    return np.frombuffer(buf, dtype="<u4", count=height * stride // 4).reshape(
        height, stride // 4
    )


def unpack(words, width):
    """(h, stride/4) uint32 -> Y (h, w), Cb (h, w/2), Cr (h, w/2) as uint16. Copies."""
    h = words.shape[0]
    comps = np.stack(
        [words & 0x3FF, (words >> 10) & 0x3FF, (words >> 20) & 0x3FF], axis=-1
    )
    comps = comps.reshape(h, -1, 12)  # one row of 6-pixel blocks
    nblk = (width + 5) // 6
    comps = comps[:, :nblk]
    y = comps[:, :, Y_IDX].reshape(h, -1)[:, :width]
    cb = comps[:, :, CB_IDX].reshape(h, -1)[:, : width // 2]
    cr = comps[:, :, CR_IDX].reshape(h, -1)[:, : width // 2]
    return y.astype(np.uint16), cb.astype(np.uint16), cr.astype(np.uint16)


def pack(y, cb, cr, stride, out=None):
    """Inverse of unpack. Writes into `out` (h, stride/4) uint32 if given (e.g. a writer grain)."""
    h, width = y.shape
    nblk = (width + 5) // 6
    comps = np.zeros((h, nblk, 12), dtype=np.uint32)
    yy = np.zeros((h, nblk * 6), np.uint32)
    yy[:, :width] = y
    cbb = np.zeros((h, nblk * 3), np.uint32)
    cbb[:, : cb.shape[1]] = cb
    crr = np.zeros((h, nblk * 3), np.uint32)
    crr[:, : cr.shape[1]] = cr
    comps[:, :, Y_IDX] = yy.reshape(h, nblk, 6)
    comps[:, :, CB_IDX] = cbb.reshape(h, nblk, 3)
    comps[:, :, CR_IDX] = crr.reshape(h, nblk, 3)
    comps = comps.reshape(h, nblk * 4, 3)
    words = comps[..., 0] | (comps[..., 1] << 10) | (comps[..., 2] << 20)
    if out is None:
        out = np.zeros((h, stride // 4), np.uint32)
    out[:, : nblk * 4] = words
    return out


def to_rgb8(y, cb, cr):
    """BT.709 limited-range 10-bit YCbCr 4:2:2 -> 8-bit RGB (h, w, 3), for previews."""
    yf = (y.astype(np.float32) - 64) / 876
    cbf = (np.repeat(cb, 2, axis=1)[:, : y.shape[1]].astype(np.float32) - 512) / 896
    crf = (np.repeat(cr, 2, axis=1)[:, : y.shape[1]].astype(np.float32) - 512) / 896
    r = yf + 1.5748 * crf
    g = yf - 0.1873 * cbf - 0.4681 * crf
    b = yf + 1.8556 * cbf
    return (np.clip(np.stack([r, g, b], -1), 0, 1) * 255 + 0.5).astype(np.uint8)


def solid_block(y, cb, cr):
    """The 4 packed words of a 6-pixel block in one solid colour."""
    return np.array(
        [
            cb | (y << 10) | (cr << 20),
            y | (cb << 10) | (y << 20),
            cr | (y << 10) | (cb << 20),
            y | (cr << 10) | (y << 20),
        ],
        dtype=np.uint32,
    )


RED_709 = (250, 409, 960)  # 10-bit limited-range BT.709 Y, Cb, Cr for pure red


def fill_box(words, x, y, w, h, colour=RED_709):
    """Fill a box directly in the packed domain, no unpack/repack.
    x and w are snapped to 6-pixel blocks, so the box is a slab of whole words."""
    b0, b1 = x // 6, (x + w + 5) // 6
    words[y : y + h, b0 * 4 : b1 * 4] = np.tile(solid_block(*colour), b1 - b0)


def rgb_to_ycbcr10(r, g, b):
    """8-bit RGB -> 10-bit limited-range BT.709 (Y, Cb, Cr), for drawing colours."""
    r, g, b = r / 255, g / 255, b / 255
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return (
        round(64 + 876 * y),
        round(512 + 896 * (b - y) / 1.8556),
        round(512 + 896 * (r - y) / 1.5748),
    )


def to_bgr8_third(words, width):
    """Fast 1/3-scale preview straight from packed v210 (e.g. 1920x1080 -> 640x360), BGR uint8.
    Takes every 3rd line, and pixels 0 and 3 of each 6-pixel block, with their own chroma
    (pixel 0: Cb0/Cr0 from word 0; pixel 3: Cb1 from word 1, Cr1 from word 2).
    Touches ~1/9 of the words and never builds the full-res planes."""
    nblk = width // 6
    blk = words[::3, : nblk * 4].reshape(-1, nblk, 4)
    w0, w1, w2 = blk[..., 0], blk[..., 1], blk[..., 2]
    h = blk.shape[0]
    y = np.stack([(w0 >> 10) & 0x3FF, (w2 >> 10) & 0x3FF], -1).reshape(h, 2 * nblk)
    cb = np.stack([w0 & 0x3FF, (w1 >> 10) & 0x3FF], -1).reshape(h, 2 * nblk)
    cr = np.stack([(w0 >> 20) & 0x3FF, w2 & 0x3FF], -1).reshape(h, 2 * nblk)
    yf = (y.astype(np.float32) - 64) * (255 / 876)
    cbf = (cb.astype(np.float32) - 512) * (255 / 896)
    crf = (cr.astype(np.float32) - 512) * (255 / 896)
    out = np.empty((h, 2 * nblk, 3), np.uint8)
    out[..., 0] = np.clip(yf + 1.8556 * cbf, 0, 255)  # B
    out[..., 1] = np.clip(yf - 0.1873 * cbf - 0.4681 * crf, 0, 255)  # G
    out[..., 2] = np.clip(yf + 1.5748 * crf, 0, 255)  # R
    return out


def draw_rect(words, x1, y1, x2, y2, colour, t=6):
    """Rectangle outline in the packed domain (vertical edges snap to 6-pixel blocks)."""
    H, W = words.shape[0], words.shape[1] // 4 * 6
    x1, x2 = max(0, int(x1)), min(W - 6, int(x2))
    y1, y2 = max(0, int(y1)), min(H - t, int(y2))
    if x2 <= x1 or y2 <= y1:
        return
    fill_box(words, x1, y1, x2 - x1, t, colour)
    fill_box(words, x1, y2, x2 - x1, t, colour)
    fill_box(words, x1, y1, t, y2 - y1 + t, colour)
    fill_box(words, x2, y1, t, y2 - y1 + t, colour)


# ---------------------------------------------------------------------------
# 4:2:2 component view. The v210 component stream, read in order, is
# Cb Y Cr Y Cb Y Cr Y ... i.e. UYVY. So 3 comps/word, regrouped by 4,
# gives one pixel PAIR per row: [Cb, Y0, Cr, Y1]. No index gathering needed.
# ---------------------------------------------------------------------------
def to_pairs(words, width):
    """(h, stride/4) uint32 -> (h, width/2, 4) uint16 [Cb, Y0, Cr, Y1]. width % 6 == 0."""
    n = width // 6 * 4
    w = words[:, :n]
    c = np.empty(w.shape + (3,), np.uint16)
    c[..., 0] = w & 0x3FF
    c[..., 1] = (w >> 10) & 0x3FF
    c[..., 2] = (w >> 20) & 0x3FF
    return c.reshape(words.shape[0], width // 2, 4)


def from_pairs(pairs, out_words):
    """Inverse of to_pairs, written into out_words (h, stride/4) uint32 (e.g. a writer grain)."""
    h = pairs.shape[0]
    c = pairs.reshape(h, -1, 3).astype(np.uint32)
    n = c.shape[1]
    out_words[:, :n] = c[..., 0] | (c[..., 1] << 10) | (c[..., 2] << 20)
    out_words[:, n:] = 0


def pairs_to_rgb8(pairs):
    """(h, w/2, 4) pairs -> 8-bit RGB preview."""
    h, w2 = pairs.shape[:2]
    y = pairs[..., [1, 3]].reshape(h, w2 * 2)
    return to_rgb8(y, pairs[..., 0], pairs[..., 2])
