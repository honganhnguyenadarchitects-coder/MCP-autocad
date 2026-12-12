"""Tests for ke_hoach — plan check, ordered drawing, rollback. ezdxf backend, no AutoCAD."""

import copy
import json

import pytest

from autocad_mcp import ke_hoach as kh
from autocad_mcp.backends.base import CommandResult
from autocad_mcp.backends.ezdxf_backend import EzdxfBackend


def _plan(**over):
    p = copy.deepcopy(kh.TEMPLATE)
    p.update(over)
    return p


@pytest.fixture
async def backend():
    b = EzdxfBackend()
    assert (await b.initialize()).ok
    for name, (w, h) in {"POS-2170": (2170, 650), "BACK-2170": (2170, 600)}.items():
        blk = b._doc.blocks.new(name)
        blk.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True)
    return b


def _errors(out):
    return " | ".join(e["loi"] for e in out["loi"])


class TestCheck:
    def test_template_is_valid(self):
        out = kh.check_plan(_plan(), {"POS-2170", "BACK-2170"}, {"A-FLOR-CSWK"})
        assert out["ok"], out
        assert out["buoc"][0]["bbox"] == [0, 0, 2170, 650]
        assert out["buoc"][1]["bbox"] == [0, 1550, 2170, 2150]
        spec = out["doi_chieu_spec"]
        assert spec["items"][0]["block"] == "POS-2170"
        assert spec["gaps"][0]["min_mm"] == 900

    def test_unknown_block_suggests_close_name(self):
        p = _plan()
        p["steps"][0]["block"] = "POS-2710"
        out = kh.check_plan(p, {"POS-2170", "BACK-2170"}, None)
        assert not out["ok"]
        assert "POS-2170" in _errors(out)

    def test_block_case_mismatch(self):
        p = _plan()
        p["steps"][0]["block"] = "pos-2170"
        assert "chu hoa" in _errors(kh.check_plan(p, {"POS-2170", "BACK-2170"}, None))

    def test_aisle_too_narrow(self):
        p = _plan()
        p["steps"][1]["y"] = 1400  # gap 750 < 900
        out = kh.check_plan(p, {"POS-2170", "BACK-2170"}, None)
        assert not out["ok"]
        assert "750" in _errors(out) and "900" in _errors(out)

    def test_overlap_detected_but_touching_is_fine(self):
        p = _plan(gaps=[])
        p["steps"][1]["y"] = 650  # touching edge: allowed
        assert kh.check_plan(p, None, None)["ok"]
        p["steps"][1]["y"] = 600  # overlaps 50 mm
        assert "chong" in _errors(kh.check_plan(p, None, None))

    def test_rotation_moves_bbox(self):
        p = _plan(gaps=[])
        p["steps"] = [{"name": "A", "op": "insert", "block": "POS-2170", "x": 1000, "y": 0,
                       "rotation": 90}]
        out = kh.check_plan(p, None, None)
        assert out["buoc"][0]["bbox"] == [350, 0, 1000, 2170]

    def test_labels_scale_layer0_units(self):
        p = _plan(units="m", gaps=[])
        p["steps"] = [
            {"name": "Nhan", "op": "text", "x": 0, "y": 0},
            {"name": "B", "op": "insert", "block": "POS-2170", "x": 0, "y": 0, "scale": 2},
            {"name": "C", "op": "rectangle", "x1": 0, "y1": 3000, "x2": 10, "y2": 3010,
             "layer": "0"},
        ]
        msg = _errors(kh.check_plan(p, None, None))
        assert "mm" in msg and "nhan" in msg and "scale" in msg and "layer 0" in msg

    def test_warnings_radian_and_fractional_mm(self):
        p = _plan(gaps=[])
        p["steps"] = [{"name": "A", "op": "insert", "block": "POS-2170", "x": 0.4, "y": 0,
                       "rotation": 1.5708}]
        out = kh.check_plan(p, None, None)
        assert out["ok"]
        text = " ".join(w["canh_bao"] for w in out["canh_bao"])
        assert "radian" in text and "le mm" in text

    def test_rectangle_needs_two_corners(self):
        p = _plan(gaps=[])
        p["steps"] = [{"name": "R", "op": "rectangle", "x": 0, "y": 0, "w": 100, "h": 50}]
        assert "2 diem goc" in _errors(kh.check_plan(p, None, None))

    def test_order_is_kept(self):
        p = _plan(gaps=[])
        out = kh.check_plan(p, None, None)
        assert [b["name"] for b in out["buoc"]] == [s["name"] for s in p["steps"]]
        assert [b["thu_tu"] for b in out["buoc"]] == [1, 2]


class TestRun:
    async def test_measures_blocks_and_draws_in_order(self, backend):
        p = _plan()
        p.pop("modules")  # sizes measured from the block definitions
        out = await kh.run_plan(backend, p)
        assert out["ok"], out
        assert [d["name"] for d in out["da_ve"]] == ["Quay truoc (POS)", "Quay sau"]
        inserts = list(backend._msp.query("INSERT"))
        assert [i.dxf.name for i in inserts] == ["POS-2170", "BACK-2170"]
        assert all(i.dxf.layer == "A-FLOR-CSWK" for i in inserts)
        assert out["layer_moi"] == ["A-FLOR-CSWK"]
        assert all(it.get("handle") for it in out["doi_chieu_spec"]["items"])
        # current layer restored
        assert backend._doc.header.get("$CLAYER", "0") == "0"

    async def test_error_draws_nothing(self, backend):
        p = _plan()
        p["steps"][1]["y"] = 1000
        out = await kh.run_plan(backend, p)
        assert not out["ok"] and out["da_ve"] == []
        assert len(backend._msp) == 0

    async def test_rollback_on_failure(self, backend, monkeypatch):
        p = _plan()
        real = backend.block_insert

        async def flaky(name, *a, **k):
            if name == "BACK-2170":
                return CommandResult(ok=False, error="AutoCAD busy")
            return await real(name, *a, **k)

        monkeypatch.setattr(backend, "block_insert", flaky)
        out = await kh.run_plan(backend, p)
        assert not out["ok"]
        assert out["loi"][-1]["buoc"] == "Quay sau"
        assert "Quay sau" in out["summary_vi"]
        assert out["da_ve"] == []
        assert len(backend._msp.query("INSERT")) == 0

    async def test_server_tool(self):
        from autocad_mcp.server import ke_hoach

        mau = json.loads(await ke_hoach(operation="mau"))
        assert "steps" in mau["plan"]
        out = json.loads(await ke_hoach(operation="kiem_tra", data={"plan": mau["plan"]}))
        # empty drawing: blocks do not exist yet
        assert not out["ok"] and "khong co trong ban ve" in _errors(out)
        bad = json.loads(await ke_hoach(operation="xyz"))
        assert "error" in bad
