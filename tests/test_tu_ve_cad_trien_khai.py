"""Tests for tu_ve_cad_trien_khai (construction drawings + QA/QC)."""

import asyncio
import json

import pytest

from autocad_mcp import tu_ve_cad_trien_khai as tk
from autocad_mcp.backends.ezdxf_backend import EzdxfBackend


def _layers(prims):
    return {p["layer"] for p in prims}


def test_validate_chain_pass_and_fail():
    ok = tk.validate_chain(2170, [335, 790, 445, 600])
    assert ok["valid"] and ok["difference_mm"] == 0
    bad = tk.validate_chain(6000, [3000, 2990])
    assert not bad["valid"] and bad["difference_mm"] == 10
    assert "DIMENSIONAL DISCREPANCY" in bad["warning_en"] and "+10 mm" in bad["warning_en"]
    assert "LECH KICH THUOC" in bad["warning_vi"]


def test_sketch_plan_bar_counter_example():
    prims, report = tk.sketch_plan(2170, 2595, 100, [335, 790, 445, 600], [650, 650, 650, 645],
                                   ["POS counter front 2085 mm"], element="counter")
    assert report["status"] == "ok" and report["layer"] == tk.LAYER_CASEWORK
    assert tk.LAYER_WALL not in _layers(prims)
    modules = [p for p in prims if p["layer"] == tk.LAYER_MODULE]
    assert len(modules) == 6
    # Module lines stop at the inner face (100 mm in), not at the outer face.
    for m in modules:
        ys = (m["p1"][1], m["p2"][1]) if m["p1"][0] == m["p2"][0] else (m["p1"][0], m["p2"][0])
        assert min(ys) == 100
    assert any(p["kind"] == "text" and p["layer"] == tk.LAYER_NOTE for p in prims)
    assert not any(p["layer"] == tk.LAYER_NPLT for p in prims)


def test_sketch_plan_discrepancy_goes_to_non_plotting_layer():
    prims, report = tk.sketch_plan(6000, 4000, 110, [3000, 2990])
    assert report["status"] == "created_with_warnings"
    warn = [p for p in prims if p["layer"] == tk.LAYER_NPLT]
    assert len(warn) == 2  # English + Vietnamese


def test_counter_recess_only_on_customer_side_and_depth_not_height():
    prims, report = tk.counter_modules([
        {"code": "S1", "name_en": "Front bar", "x_mm": 0, "y_mm": 0, "w_mm": 3600, "d_mm": 850,
         "h_mm": 1050, "recess_type": "toe_kick", "recess_depth_mm": 100, "recess_height_mm": 120},
    ])
    hidden = [p for p in prims if p["layer"] == tk.LAYER_CASEWORK_HIDDEN]
    assert len(hidden) == 1 and hidden[0]["p1"][1] == 100  # front side only
    elev_lines = [p for p in prims if p["kind"] == "line" and p["layer"] == tk.LAYER_ELEV]
    base = report["elevation_baseline_y"]
    heights = sorted(round(p["p1"][1] - base) for p in elev_lines)
    assert heights == [120, 1010]  # toe kick height and underside of top, not the 100 mm depth
    assert report["issues"] and report["issues"][0]["rule_id"] == "F-04"  # 100 mm < 200 mm rule


def test_counter_rejects_recess_deeper_than_counter():
    with pytest.raises(ValueError):
        tk.counter_modules([{"x_mm": 0, "y_mm": 0, "w_mm": 1000, "d_mm": 300, "h_mm": 900,
                             "recess_depth_mm": 300}])


def test_required_toilets_rule():
    assert tk.required_toilets(40) == {"rooms": 1, "separate": False, "extra_fixtures": 0}
    assert tk.required_toilets(62)["rooms"] == 2
    assert tk.required_toilets(151)["extra_fixtures"] == 2


def test_qc_check_layout_flags_each_rule():
    issues = tk.qc_check_layout({
        "seats_total": 62, "toilet_rooms": 1,
        "aisles": [{"name": "Main aisle", "clear_width_mm": 1000}],
        "counters": [{"code": "S1", "recess_type": "overhang", "recess_depth_mm": 150}],
        "parking": {"motorbike": 20, "car": 0},
    })
    assert {i["rule_id"] for i in issues} == {"F-01", "F-02", "F-03", "F-04"}
    assert [i["issue_id"] for i in issues] == ["QC-A01", "QC-A02", "QC-A03", "QC-A04"]


def test_normalize_findings_accepts_draft_keys_and_fixes_page():
    rows = tk.normalize_findings([{"ma_loi": "QC-01", "muc_do": "Cao", "nhom": "Khi_Hau_Outdoor",
                                   "nguon_va_trang": "HSKT_2D tr.6-8", "mo_ta_loi_va_xung_dot": "x"}])
    r = rows[0]
    assert r["severity"] == "High" and r["category"] == "OUTDOOR"
    assert r["page"] == 6 and r["page_assumed"] is True
    assert r["description_vi"] == "x"


def test_export_issue_log_xlsx_and_csv(tmp_path):
    findings = [{"issue_id": "QC-01", "severity": "Low", "page": 2, "description_en": "Missing tag"}]
    res = tk.export_issue_log(findings, str(tmp_path / "log.json"), str(tmp_path / "log.xlsx"))
    assert res["count"] == 1 and (tmp_path / "log.xlsx").exists()
    assert json.loads((tmp_path / "log.json").read_text(encoding="utf-8"))[0]["page"] == 2
    tk.export_issue_log(findings, str(tmp_path / "log2.json"), str(tmp_path / "log.csv"))
    assert "Severity / Muc do" in (tmp_path / "log.csv").read_text(encoding="utf-8-sig")


def test_markup_pdf_adds_real_annotations(tmp_path):
    import pymupdf

    src = tmp_path / "in.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.new_page()
    doc.save(src)
    doc.close()
    res = tk.markup_pdf(str(src), str(tmp_path / "out.pdf"), [
        {"issue_id": "QC-01", "severity": "High", "page": 2, "box": [50, 50, 200, 200],
         "description_vi": "Đệm mút ngoài trời"},
        {"issue_id": "QC-02", "page": 1, "description_en": "Aisle 1000 mm"},
        {"issue_id": "QC-03", "page": 9},
    ])
    assert res["comments"] == 2 and res["skipped"][0]["issue_id"] == "QC-03"
    out = pymupdf.open(tmp_path / "out.pdf")
    annots = [a for p in out for a in p.annots()]
    assert len(annots) == 2
    assert any("Đệm mút" in a.info["content"] for a in annots)


def test_draw_to_dxf_end_to_end(tmp_path):
    async def run():
        backend = EzdxfBackend()
        await backend.initialize()
        await tk.setup(backend)
        prims, _ = tk.sketch_plan(6000, 4000, 110, [3000, 2990])
        out = tmp_path / "plan.dxf"
        result = await tk.draw(backend, prims, str(out))
        return backend, result, out

    backend, result, out = asyncio.run(run())
    assert result.ok, result.payload
    assert out.exists()
    layer = backend._doc.layers.get(tk.LAYER_NPLT)
    assert layer.dxf.plot == 0
    assert "Non-plotting" in layer.description
