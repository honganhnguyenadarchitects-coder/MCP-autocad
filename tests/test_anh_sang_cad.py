"""Tests for anh_sang_cad (image of a plan -> CAD)."""

import asyncio
import io

import pytest
from PIL import Image, ImageDraw

from autocad_mcp import anh_sang_cad as asc
from autocad_mcp import tu_ve_cad_trien_khai as tk
from autocad_mcp.backends.ezdxf_backend import EzdxfBackend


@pytest.fixture
def sketch(tmp_path):
    """A 6000 x 4000 mm room drawn at 0.1 px/mm (600 x 400 px) with 100 px margins."""
    img = Image.new("RGB", (800, 600), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([100, 100, 700, 500], outline="black", width=3)
    d.line([(400, 100), (400, 500)], fill="black", width=2)
    path = tmp_path / "sketch.png"
    img.save(path)
    return str(path)


def _spec(path, **kw):
    spec = {
        "path": path,
        "calibration": {"p1_px": [100, 500], "p2_px": [700, 500], "distance_mm": 6000},
        # rough, hand-wobbly points (a few px off)
        "walls": [{"points_px": [[102, 498], [697, 503], [701, 99], [98, 102]], "closed": True,
                   "thickness_mm": 200,
                   "openings": [{"segment": 0, "at_px": [250, 500], "width_mm": 900, "type": "door"},
                                {"segment": 2, "at_px": [550, 100], "width_mm": 1200, "type": "window"}]},
                  {"points_px": [[403, 497], [397, 103]], "thickness_mm": 100}],
        "dims": [{"axis": "x", "start_px": [100, 560], "values_mm": [3000, 3000], "overall_mm": 6000},
                 {"axis": "y", "start_px": [60, 500], "values_mm": [4000]}],
    }
    spec.update(kw)
    return spec


def test_view_is_small_and_grid_in_original_px(sketch):
    img = asc.open_image(sketch)
    jpg, meta = asc.render_view(img, max_side=400)
    assert meta["image_px"] == [800, 600] and max(meta["view_px"]) == 400
    assert Image.open(io.BytesIO(jpg)).format == "JPEG"
    _, zoom = asc.render_view(img, crop=[100, 100, 300, 300], max_side=400)
    assert zoom["view_origin_px"] == [100, 100] and zoom["view_scale"] == 1.0


def test_trace_snaps_rough_points_to_written_dimensions(sketch):
    r = asc.trace(_spec(sketch))
    outer = r["walls"][0]["points"]
    assert sorted(set(p[0] for p in outer)) == [0, 6000]
    assert sorted(set(p[1] for p in outer)) == [0, 4000]
    partition = r["walls"][1]["points"]
    assert partition[0][0] == partition[1][0] == 3000  # straightened and on the dimension mark
    assert not r["questions"]
    door, window = r["walls"][0]["openings"]
    assert door["offset"] == pytest.approx(1050, abs=40)
    assert window["width"] == 1200


def test_trace_flags_sketch_vs_written_mismatch_and_bad_totals(sketch):
    spec = _spec(sketch)
    spec["dims"][0]["values_mm"] = [3200, 2800]  # partition written at 3200, drawn at 3000
    spec["dims"][0]["overall_mm"] = 6100
    r = asc.trace(spec)
    assert r["walls"][1]["points"][0][0] == 3200
    assert any("lech" in f["vi"] for f in r["findings"])
    assert any("LECH KICH THUOC" in q for q in r["questions"])


def test_trace_without_dimensions_asks(sketch):
    spec = _spec(sketch, dims=[])
    r = asc.trace(spec)
    assert r["questions"]


def test_perspective_calibration_maps_corners():
    cal = asc.calibration({"corners_px": [[120, 520], [690, 480], [650, 110], [140, 90]],
                           "width_mm": 6000, "height_mm": 4000}, [])
    m = cal["matrix"]
    for px, mm in zip([[120, 520], [690, 480], [650, 110], [140, 90]],
                      [(0, 0), (6000, 0), (6000, 4000), (0, 4000)]):
        assert asc._apply(m, px) == pytest.approx(mm, abs=1e-6)


def test_summary_is_compact_and_draw_reuses_trace(sketch, tmp_path):
    r = asc.trace(_spec(sketch))
    tid = asc.store(r, sketch, 1)
    s = asc.summary(r, tid)
    assert s["extent_mm"] == [6000, 4000] and s["openings"] == 2
    assert "points" not in str(s)
    assert asc.preview(r, asc.open_image(sketch))[:2] == b"\xff\xd8"

    async def run():
        backend = EzdxfBackend()
        await backend.initialize()
        out = await asc.draw(backend, tid, str(tmp_path / "plan.dxf"))
        return backend, out

    backend, out = asyncio.run(run())
    assert out["ok"], out
    msp = backend._doc.modelspace()
    layers = {e.dxf.layer for e in msp}
    assert {tk.LAYER_WALL, asc.LAYER_DOOR, asc.LAYER_GLAZ, tk.LAYER_DIMS, asc.LAYER_UNDERLAY} <= layers
    img = next(e for e in msp if e.dxftype() == "IMAGE")
    assert img.dxf.layer == asc.LAYER_UNDERLAY
    assert img.dxf.insert[0] == pytest.approx(-1000) and img.dxf.insert[1] == pytest.approx(-1000)
    assert backend._doc.layers.get(asc.LAYER_UNDERLAY).dxf.plot == 0


def test_perspective_underlay_is_rectified(sketch, tmp_path):
    spec = _spec(sketch, calibration={"corners_px": [[100, 500], [700, 500], [700, 100], [100, 100]],
                                      "width_mm": 6000, "height_mm": 4000})
    r = asc.trace(spec)
    u = asc.underlay_image(r, asc.open_image(sketch), str(tmp_path), max_side=800)
    assert u["width_mm"] == pytest.approx(8000, rel=0.01)
    assert u["insert"] == pytest.approx([-1000, -1000], abs=1)


def test_unknown_trace_id():
    with pytest.raises(KeyError):
        asc.get_trace("nope")
