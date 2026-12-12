"""Tests for doi_chieu (check the drawing against the reference table)."""

import json

import ezdxf
import pytest

from autocad_mcp import doi_chieu as dc
from autocad_mcp.backends.ezdxf_backend import EzdxfBackend

LAYER = "A-FLOR-CSWK"


def _rect(w, h):
    pts = [(0, 0), (w, 0), (w, h), (0, h), (0, 0)]
    return [{"type": "LINE", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1]} for a, b in zip(pts, pts[1:])]


async def _backend_with_counters():
    b = EzdxfBackend()
    await b.initialize()
    await b.block_define("POS", _rect(2170, 650))
    await b.block_define("BACK", _rect(2170, 600))
    front = await b.block_insert("POS", 0, 0)
    back = await b.block_insert("BACK", 0, 1550)
    for h in (front.payload["handle"], back.payload["handle"]):
        b._doc.entitydb.get(h).dxf.layer = LAYER
    return b


def _spec(**over):
    spec = {
        "tolerance_mm": 1,
        "layers": [LAYER],
        "items": [
            {"name": "Quay truoc", "type": "INSERT", "block": "POS", "x": 0, "y": 0, "w": 2170, "h": 650,
             "rotation": 0},
            {"name": "Quay sau", "type": "INSERT", "block": "BACK", "bbox": [0, 1550, 2170, 2150]},
        ],
        "gaps": [{"name": "Loi di", "a": "Quay truoc", "b": "Quay sau", "axis": "y", "min_mm": 900}],
    }
    spec.update(over)
    return spec


async def test_extents_reads_block_bbox_and_rotation():
    b = await _backend_with_counters()
    res = await b.entity_extents(LAYER)
    assert res.ok and res.payload["count"] == 2
    front = res.payload["entities"][0]
    assert front["type"] == "INSERT" and front["block"] == "POS"
    assert front["bbox"] == [0, 0, 2170, 650]
    assert front["rotation"] == 0


async def test_verify_all_match():
    b = await _backend_with_counters()
    report = dc.verify(_spec(), (await b.entity_extents()).payload["entities"])
    assert report["ok"], report
    assert report["counts"] == {"khop": 2, "lech": 0, "thieu": 0}
    assert report["gaps"][0]["actual_mm"] == 900
    assert report["summary_vi"].startswith("KHOP")


async def test_verify_flags_wrong_position_size_block_and_aisle():
    b = await _backend_with_counters()
    ents = (await b.entity_extents()).payload["entities"]
    spec = _spec()
    spec["items"][0]["w"] = 2085                      # size differs from the drawing
    spec["items"][1]["bbox"] = [0, 1600, 2170, 2200]  # drawn 50 mm too low
    spec["gaps"][0]["min_mm"] = 950
    report = dc.verify(spec, ents)
    assert not report["ok"]
    assert report["items"][0]["status"] == "lech" and "kich thuoc" in report["items"][0]["problems"][0]
    assert report["items"][1]["status"] == "lech" and "vi tri" in report["items"][1]["problems"][0]
    assert report["gaps"][0]["status"] == "lech"

    spec = _spec()
    spec["items"][0]["block"] = "POS-OTHER"
    spec["items"][0]["rotation"] = 90
    probs = dc.verify(spec, ents)["items"][0]["problems"]
    assert any("block" in p for p in probs) and any("goc xoay" in p for p in probs)


async def test_verify_missing_and_extra_details():
    b = await _backend_with_counters()
    await b.create_text(100, 100, "POS-01", 100, 0, LAYER)  # a label the reference does not have
    await b.create_dimension_linear(0, 0, 2170, 0, 0, -500)   # dimensions are ignored by default
    ents = (await b.entity_extents()).payload["entities"]
    spec = _spec()
    spec["items"].append({"name": "Tu lanh", "type": "INSERT", "block": "FRIDGE", "bbox": [0, 0, 600, 600]})
    report = dc.verify(spec, ents)
    assert not report["ok"]
    assert report["items"][2]["status"] == "thieu"
    assert [e["type"] for e in report["extras"]] == ["TEXT"]
    assert dc.verify(_spec(allow_extra=True), ents)["ok"]


def test_extents_from_saved_dxf(tmp_path):
    doc = ezdxf.new()
    doc.modelspace().add_line((0, 0), (900, 0), dxfattribs={"layer": "A-WALL"})
    path = tmp_path / "plan.dxf"
    doc.saveas(path)
    ents = dc.extents_from_dxf(str(path))
    assert ents[0]["type"] == "LINE" and ents[0]["length"] == 900
    spec = {"items": [{"name": "Tuong", "type": "LINE", "layer": "A-WALL", "length": 900,
                       "bbox": [0, 0, 900, 0]}]}
    assert dc.verify(spec, ents)["ok"]


def test_com_type_names_normalized():
    assert dc.normalize_type("AcDbBlockReference") == "INSERT"
    assert dc.normalize_type("AcDbRotatedDimension") == "DIMENSION"
    assert dc.normalize_type("AcDbPolyline") == "LWPOLYLINE"


@pytest.mark.asyncio
async def test_tool_verify_reports_failure_at_top_level(tmp_path):
    from autocad_mcp.server import doi_chieu

    tpl = json.loads(await doi_chieu(operation="template"))
    assert tpl["payload"]["spec"]["items"]
    doc = ezdxf.new()
    doc.modelspace().add_lwpolyline([(0, 0), (1000, 0), (1000, 500), (0, 500)], close=True)
    path = tmp_path / "x.dxf"
    doc.saveas(path)
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps({"items": [{"name": "Ban", "type": "LWPOLYLINE",
                                                "bbox": [0, 0, 1200, 500]}]}), encoding="utf-8")
    out = json.loads(await doi_chieu(operation="verify",
                                     data={"dxf_path": str(path), "spec_path": str(spec_path)}))
    assert out["ok"] is False and out["error"].startswith("CHUA KHOP")


def test_extents_from_com_fake_model_space():
    import math

    class Ref:
        Handle, ObjectName, Layer = "2A", "AcDbBlockReference", LAYER
        EffectiveName, Name = "POS", "*U3"
        InsertionPoint, Rotation = (0.0, 0.0, 0.0), math.radians(90)
        XScaleFactor = YScaleFactor = 1.0

        def GetBoundingBox(self):
            return (-650.0, 0.0, 0.0), (0.0, 2170.0, 0.0)

    class MS:
        Count = 1

        def Item(self, i):
            return Ref()

    rec = dc.extents_from_com(MS())[0]
    assert rec["type"] == "INSERT" and rec["block"] == "POS" and rec["rotation"] == 90
    assert rec["bbox"] == [-650, 0, 0, 2170]
