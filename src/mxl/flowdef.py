# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""Helpers to build NMOS flow definitions accepted by mxlCreateFlowWriter."""

from __future__ import annotations

import copy
import uuid
from typing import Optional

from ._time import Rate, RateLike

GROUPHINT_TAG = "urn:x-nmos:tag:grouphint/v1.0"

FORMAT_VIDEO = "urn:x-nmos:format:video"
FORMAT_AUDIO = "urn:x-nmos:format:audio"
FORMAT_DATA = "urn:x-nmos:format:data"

_ROLE = {FORMAT_VIDEO: "Video", FORMAT_AUDIO: "Audio", FORMAT_DATA: "Data"}


def _id(v) -> str:
    return str(uuid.uuid4() if v is None else uuid.UUID(str(v)))


def _grouphint(group: str, fmt: str, role: Optional[str]) -> dict:
    return {GROUPHINT_TAG: [f"{group}:{role or _ROLE.get(fmt, 'Data')}"]}


def video_v210(*, width: int, height: int, rate: RateLike, label: str, group: Optional[str] = None,
               flow_id=None, interlace_mode: str = "progressive", colorspace: str = "BT709",
               parents=(), description: Optional[str] = None) -> dict:
    """A v210 (10-bit 4:2:2) video flow definition."""
    r = Rate(rate)
    if height <= 0 or width <= 0:
        raise ValueError("width and height must be positive")
    return {
        "id": _id(flow_id),
        "label": label,
        "description": description or label,
        "format": FORMAT_VIDEO,
        "media_type": "video/v210",
        "tags": _grouphint(group or label, FORMAT_VIDEO, None),
        "parents": [str(p) for p in parents],
        "grain_rate": r.to_json(),
        "frame_width": int(width),
        "frame_height": int(height),
        "interlace_mode": interlace_mode,
        "colorspace": colorspace,
        "components": [
            {"name": "Y", "width": int(width), "height": int(height), "bit_depth": 10},
            {"name": "Cb", "width": int(width) // 2, "height": int(height), "bit_depth": 10},
            {"name": "Cr", "width": int(width) // 2, "height": int(height), "bit_depth": 10},
        ],
    }


def audio_float32(*, channels: int, label: str, sample_rate: int = 48000, group: Optional[str] = None,
                  flow_id=None, parents=(), description: Optional[str] = None) -> dict:
    """A 32-bit float PCM audio flow definition."""
    if channels <= 0:
        raise ValueError("channels must be positive")
    return {
        "id": _id(flow_id),
        "label": label,
        "description": description or label,
        "format": FORMAT_AUDIO,
        "media_type": "audio/float32",
        "tags": _grouphint(group or label, FORMAT_AUDIO, None),
        "parents": [str(p) for p in parents],
        "sample_rate": {"numerator": int(sample_rate)},
        "channel_count": int(channels),
        "bit_depth": 32,
    }


def data_smpte291(*, rate: RateLike, label: str, group: Optional[str] = None, flow_id=None,
                  parents=(), description: Optional[str] = None) -> dict:
    """An ancillary-data (SMPTE ST 291) flow definition."""
    return {
        "id": _id(flow_id),
        "label": label,
        "description": description or label,
        "format": FORMAT_DATA,
        "media_type": "video/smpte291",
        "tags": _grouphint(group or label, FORMAT_DATA, None),
        "parents": [str(p) for p in parents],
        "grain_rate": Rate(rate).to_json(),
    }


def derive(src_def: dict, *, label: str, flow_id=None, group: Optional[str] = None,
           role: Optional[str] = None, **overrides) -> dict:
    """Output flow definition for a processing function: new id, parents = [source],
    same media parameters, own grouphint tag. Extra keyword args override fields."""
    d = copy.deepcopy(src_def)
    for k in [k for k in d if k.startswith("$")]:
        del d[k]
    d["id"] = _id(flow_id)
    d["label"] = label
    d["description"] = overrides.pop("description", label)
    d["parents"] = [src_def["id"]]
    tags = d.setdefault("tags", {})
    tags[GROUPHINT_TAG] = _grouphint(group or label, d.get("format", ""), role)[GROUPHINT_TAG]
    d.update(overrides)
    return d
