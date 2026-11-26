# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
import json
import os
import uuid
from fractions import Fraction

import pytest

import mxl


def test_version_matches_headers():
    v = mxl.libmxl_version()
    assert v.major == mxl.HEADER_VERSION[0]
    assert v.full


@pytest.mark.parametrize("arg,expected", [
    ((30000, 1001), (30000, 1001)),
    (("30000/1001",), (30000, 1001)),
    ((Fraction(25),), (25, 1)),
    ((50,), (50, 1)),
    (({"numerator": 48000},), (48000, 1)),
    (({"numerator": 60000, "denominator": 1001},), (60000, 1001)),
])
def test_rate_parsing(arg, expected):
    r = mxl.Rate(*arg)
    assert (r.num, r.den) == expected
    assert mxl.Rate(r) == r
    assert hash(r) == hash(mxl.Rate(*expected))


def test_rate_rejects_nonpositive():
    with pytest.raises(ValueError):
        mxl.Rate(0)


def test_clock_is_consistent():
    r = mxl.Rate(50)
    i = r.current_index()
    t = r.index_to_ns(i)
    assert r.ns_to_index(t) == i
    assert abs(mxl.now_ns() - t) < 2 * r.period_ns + 50_000_000
    assert r.ns_until_index(i + 3) <= 4 * r.period_ns


def test_instance_needs_existing_domain(tmp_path):
    with pytest.raises(FileNotFoundError):
        mxl.Instance(str(tmp_path / "missing"))


def test_instance_from_env(domain, monkeypatch):
    monkeypatch.setenv("MXL_DOMAIN", domain)
    with mxl.Instance() as inst:
        assert inst.domain == os.path.abspath(domain)


def test_instance_without_domain(monkeypatch):
    monkeypatch.delenv("MXL_DOMAIN", raising=False)
    with pytest.raises(ValueError):
        mxl.Instance()


def test_close_releases_children(domain, video_def):
    inst = mxl.Instance(domain)
    w = inst.writer(video_def)
    r = inst.reader(w.flow_id)
    inst.close()
    inst.close()  # idempotent
    assert inst.closed and w.closed and r.closed
    with pytest.raises(mxl.ClosedError):
        r.head_index
    with pytest.raises(mxl.ClosedError):
        inst.reader(w.flow_id)


def test_reader_unknown_flow(inst):
    with pytest.raises(mxl.FlowNotFound):
        inst.reader(uuid.uuid4())
    with pytest.raises(mxl.FlowNotFound):
        inst.flow_def(uuid.uuid4())


def test_bad_flow_id_string(inst):
    with pytest.raises(ValueError):
        inst.reader("not-a-uuid")


def test_writer_rejects_bad_def(inst):
    with pytest.raises(ValueError):
        inst.writer({"label": "no id"})
    with pytest.raises(mxl.MxlError):
        inst.writer({"id": str(uuid.uuid4()), "format": "urn:x-nmos:format:video"})


def test_flow_def_roundtrip_and_listing(inst, video_def):
    with inst.writer(video_def) as w:
        assert w.created
        d = inst.flow_def(w.flow_id)
        assert d["id"] == video_def["id"]
        assert d["frame_width"] == 192
        assert json.loads(inst.flow_def_json(w.flow_id)) == d
        assert w.flow_id in inst.flow_ids()
        assert dict(inst.flows())[w.flow_id]["label"] == "pytest video"
        assert inst.is_active(w.flow_id)


def test_derive_flow_def(video_def):
    out = mxl.flowdef.derive(video_def, label="echo", group="Echo")
    assert out["id"] != video_def["id"]
    assert out["parents"] == [video_def["id"]]
    assert out["tags"][mxl.flowdef.GROUPHINT_TAG] == ["Echo:Video"]
    assert out["frame_width"] == video_def["frame_width"]
    assert video_def["tags"][mxl.flowdef.GROUPHINT_TAG] != out["tags"][mxl.flowdef.GROUPHINT_TAG]


def test_options_dict(inst, video_def):
    with inst.writer(video_def, options={"maxCommitBatchSizeHint": 1}) as w:
        assert w.config.max_commit_batch_size_hint == 1


def test_options_invalid(inst, video_def):
    with pytest.raises(mxl.MxlError):
        inst.writer(video_def, options={"maxCommitBatchSizeHint": 0})


def test_status_errors_map():
    with pytest.raises(mxl.TooLate):
        mxl.check(mxl.Status.TOO_LATE)
    with pytest.raises(ValueError):
        mxl.check(mxl.Status.INVALID_ARG)
    e = mxl.MxlError(9999)
    assert "9999" in str(e)
    mxl.check(mxl.Status.OK)


def test_is_tmpfs(domain):
    assert isinstance(mxl.is_tmpfs(domain), bool)
