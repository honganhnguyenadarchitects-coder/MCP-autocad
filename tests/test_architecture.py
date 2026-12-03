"""Tests for architectural helpers (walls, doors, windows, grids, rooms)."""

import json
import math

import pytest

from autocad_mcp import architecture as arch


def _polys(prims):
    return [p for p in prims if p["kind"] == "polyline"]


def test_offset_path_mitres_corner():
    pts = arch.offset_path([(0, 0), (1000, 0), (1000, 1000)], 100, closed=False)
    assert pts[0] == pytest.approx((0, 100))
    assert pts[1] == pytest.approx((900, 100))
    assert pts[2] == pytest.approx((900, 1000))


def test_closed_wall_without_openings_gives_two_faces():
    prims = arch.wall_primitives([(0, 0), (4000, 0), (4000, 3000), (0, 3000)], 200, closed=True)
    polys = _polys(prims)
    assert len(polys) == 2
    outer, inner = sorted(polys, key=lambda p: arch.polygon_area(p["points"]))[::-1]
    assert arch.polygon_area(outer["points"]) == pytest.approx(4200 * 3200)
    assert arch.polygon_area(inner["points"]) == pytest.approx(3800 * 2800)


def test_open_wall_is_closed_outline_and_hatchable():
    prims = arch.wall_primitives([(0, 0), (5000, 0)], 200, hatch="ANSI31")
    polys = _polys(prims)
    assert len(polys) == 1
    assert arch.polygon_area(polys[0]["points"]) == pytest.approx(5000 * 200)
    assert prims[1]["kind"] == "hatch" and prims[1]["target"] == 0


def test_door_cuts_wall_and_draws_leaf_and_arc():
    prims = arch.wall_primitives(
        [(0, 0), (5000, 0)], 200,
        openings=[{"segment": 0, "offset": 1000, "width": 900, "type": "door", "label": "D1"}],
    )
    walls = [p for p in _polys(prims) if p["layer"] == arch.LAYER_WALL]
    assert len(walls) == 2
    total = sum(arch.polygon_area(p["points"]) for p in walls)
    assert total == pytest.approx((5000 - 900) * 200)
    arcs = [p for p in prims if p["kind"] == "arc"]
    assert len(arcs) == 1
    arc = arcs[0]
    assert arc["radius"] == pytest.approx(900)
    assert arc["center"] == pytest.approx([1000, 100])  # hinge at start, on the left face
    sweep = (arc["end_angle"] - arc["start_angle"]) % 360
    assert sweep == pytest.approx(90)
    assert any(p["kind"] == "text" and p["text"] == "D1" for p in prims)


def test_double_door_and_window():
    prims = arch.wall_primitives(
        [(0, 0), (6000, 0)], 220,
        openings=[
            {"segment": 0, "offset": 500, "width": 1400, "type": "door", "double": True},
            {"segment": 0, "offset": 3000, "width": 1800, "type": "window"},
        ],
    )
    assert len([p for p in prims if p["kind"] == "arc"]) == 2
    assert len([p for p in prims if p["kind"] == "line"]) == 4  # window glass lines
    assert len([p for p in _polys(prims) if p["layer"] == arch.LAYER_WALL]) == 3


def test_closed_wall_with_opening_joins_runs():
    prims = arch.wall_primitives(
        [(0, 0), (4000, 0), (4000, 3000), (0, 3000)], 200, closed=True,
        openings=[{"segment": 0, "offset": 1000, "width": 1000, "type": "opening"}],
    )
    walls = _polys(prims)
    assert len(walls) == 1
    ring = 4200 * 3200 - 3800 * 2800
    assert arch.polygon_area(walls[0]["points"]) == pytest.approx(ring - 1000 * 200)


def test_opening_validation():
    with pytest.raises(ValueError):
        arch.wall_primitives([(0, 0), (1000, 0)], 200, openings=[{"segment": 0, "offset": 500, "width": 900}])
    with pytest.raises(ValueError):
        arch.wall_primitives([(0, 0), (1000, 0)], 200, openings=[{"segment": 3, "width": 500}])
    with pytest.raises(ValueError):
        arch.wall_primitives(
            [(0, 0), (5000, 0)], 200,
            openings=[{"segment": 0, "offset": 0, "width": 1000}, {"segment": 0, "offset": 500, "width": 1000}],
        )


def test_room_top_side_offset_measured_from_left():
    prims = arch.room_primitives(0, 0, 4000, 3000, 200,
                                 openings=[{"side": "top", "offset": 300, "width": 900, "type": "door"}],
                                 name="P.KHACH")
    arc = next(p for p in prims if p["kind"] == "arc")
    # hinge "start" = left end of the opening on the top wall, swinging into the room
    assert arc["center"] == pytest.approx([300, 2900])
    assert any(p["kind"] == "text" and p["text"] == "P.KHACH" for p in prims)
    area = next(p for p in prims if p["kind"] == "text" and p["text"].startswith("S ="))
    assert area["text"] == "S = 10.64 m2"  # 3.8 x 2.8


def test_grid_labels_and_dimensions():
    prims = arch.grid_primitives([3600, 4200], [4500])
    texts = [p["text"] for p in prims if p["kind"] == "text"]
    assert texts == ["1", "2", "3", "A", "B"]
    dims = [p for p in prims if p["kind"] == "dim"]
    assert len(dims) == 2 + 1 + 1  # x chain, x overall, y chain
    assert arch._letter(8) == "J"  # I is skipped


def test_area_and_centroid():
    pts = [(0, 0), (4000, 0), (4000, 2000), (0, 2000)]
    assert arch.polygon_area(pts) == pytest.approx(8e6)
    assert arch.polygon_centroid(pts) == pytest.approx((2000, 1000))


async def test_architecture_tool_on_ezdxf(tmp_path):
    from autocad_mcp import server

    setup = json.loads(await server.architecture(operation="setup", data={"dim_scale": 100}))
    assert setup["ok"], setup
    grid = json.loads(await server.architecture(
        operation="grid", data={"x_spacings": [3600, 4200], "y_spacings": [4500]}))
    assert grid["ok"] and grid["payload"]["created"] > 0
    cols = json.loads(await server.architecture(
        operation="columns", data={"x_spacings": [3600, 4200], "y_spacings": [4500]}))
    assert cols["ok"] and cols["payload"]["created"] == 12  # 6 columns + 6 fills
    room = json.loads(await server.architecture(operation="room", data={
        "x": 0, "y": 0, "width": 3600, "depth": 4500, "name": "PHONG NGU", "hatch": "ANSI31",
        "openings": [{"side": "bottom", "width": 900, "type": "door"},
                     {"side": "right", "width": 1200, "type": "window"}]}))
    assert room["ok"], room

    path = tmp_path / "plan.dxf"
    saved = json.loads(await server.drawing(operation="save", data={"path": str(path)}))
    assert saved["ok"]

    import ezdxf
    doc = ezdxf.readfile(str(path))
    layers = {e.dxf.layer for e in doc.modelspace()}
    assert {"A-TUONG", "A-CUA", "A-TRUC", "A-COT", "A-KICHTHUOC", "A-CHU"} <= layers
    assert doc.layers.get("A-TRUC").dxf.linetype.upper() == "CENTER"
    dim = next(e for e in doc.modelspace() if e.dxftype() == "DIMENSION")
    heights = [e.dxf.char_height for e in doc.blocks[dim.dxf.geometry] if e.dxftype() == "MTEXT"]
    assert heights and math.isclose(heights[0], 250)


async def test_architecture_area_needs_no_backend():
    from autocad_mcp import server

    out = json.loads(await server.architecture(operation="area", data={"points": [[0, 0], [3000, 0], [3000, 3000]]}))
    assert out["payload"]["area_m2"] == pytest.approx(4.5)
