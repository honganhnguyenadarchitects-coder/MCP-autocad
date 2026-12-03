"""Architectural drawing helpers (walls, doors, windows, grids, columns, rooms).

Geometry is computed here as backend-neutral primitives, then drawn through the normal
backend API, so the same request works on full AutoCAD (COM), AutoCAD LT (File IPC)
and headless DXF (ezdxf).

Units: drawing units are assumed to be millimetres unless `unit="m"` is given.
Angles are in degrees.
"""

from __future__ import annotations

import math
from typing import Any

from autocad_mcp.backends.base import AutoCADBackend, CommandResult

Point = tuple[float, float]

# Standard layers (Vietnamese office style, names without diacritics for compatibility)
DEFAULT_LAYERS: dict[str, dict[str, Any]] = {
    "A-TUONG": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.5, "desc": "Tuong"},
    "A-HATCH-TUONG": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.09, "desc": "Hatch tuong"},
    "A-COT": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.5, "desc": "Cot"},
    "A-CUA": {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Cua di, cua so"},
    "A-TRUC": {"color": 1, "linetype": "CENTER", "lineweight": 0.18, "desc": "Truc dinh vi"},
    "A-KICHTHUOC": {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Kich thuoc"},
    "A-CHU": {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Chu, ten phong"},
    "A-THIETBI": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Noi that, thiet bi"},
}

LAYER_WALL = "A-TUONG"
LAYER_WALL_HATCH = "A-HATCH-TUONG"
LAYER_COLUMN = "A-COT"
LAYER_OPENING = "A-CUA"
LAYER_GRID = "A-TRUC"
LAYER_DIM = "A-KICHTHUOC"
LAYER_TEXT = "A-CHU"


# ---------------------------------------------------------------------------
# Vector helpers
# ---------------------------------------------------------------------------


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def _add(a: Point, b: Point) -> Point:
    return (a[0] + b[0], a[1] + b[1])


def _mul(a: Point, k: float) -> Point:
    return (a[0] * k, a[1] * k)


def _unit(a: Point) -> Point:
    length = math.hypot(a[0], a[1])
    if length < 1e-9:
        raise ValueError("Hai diem trung nhau (doan tuong do dai bang 0)")
    return (a[0] / length, a[1] / length)


def _left(d: Point) -> Point:
    return (-d[1], d[0])


def _cross(a: Point, b: Point) -> float:
    return a[0] * b[1] - a[1] * b[0]


def _r(p: Point) -> list[float]:
    return [round(p[0], 6), round(p[1], 6)]


def _clean_points(points) -> list[Point]:
    pts: list[Point] = []
    for p in points:
        q = (float(p[0]), float(p[1]))
        if not pts or math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > 1e-9:
            pts.append(q)
    return pts


def offset_path(points: list[Point], offset: float, closed: bool) -> list[Point]:
    """Offset a polyline by `offset` toward its left side with mitred corners."""
    n = len(points)
    seg_count = n if closed else n - 1
    dirs = [_unit(_sub(points[(i + 1) % n], points[i])) for i in range(seg_count)]
    result: list[Point] = []
    for i in range(n):
        prev_d = dirs[i - 1] if (closed or i > 0) else None
        next_d = dirs[i] if (closed or i < n - 1) else None
        if prev_d is None or next_d is None:
            d = next_d or prev_d
            result.append(_add(points[i], _mul(_left(d), offset)))
            continue
        a = _add(points[i], _mul(_left(prev_d), offset))
        b = _add(points[i], _mul(_left(next_d), offset))
        denom = _cross(prev_d, next_d)
        if abs(denom) < 1e-9:
            result.append(b)  # collinear
            continue
        t = _cross(_sub(b, a), next_d) / denom
        result.append(_add(a, _mul(prev_d, t)))
    return result


# ---------------------------------------------------------------------------
# Walls with openings
# ---------------------------------------------------------------------------


def _face_offsets(thickness: float, justify: str) -> tuple[float, float]:
    justify = (justify or "center").lower()
    if justify in ("left", "trai"):
        return thickness, 0.0
    if justify in ("right", "phai"):
        return 0.0, -thickness
    return thickness / 2, -thickness / 2


def _normalize_openings(openings, centerline: list[Point], closed: bool) -> dict[int, list[dict]]:
    seg_count = len(centerline) if closed else len(centerline) - 1
    by_segment: dict[int, list[dict]] = {}
    for raw in openings or []:
        o = dict(raw)
        seg = int(o.get("segment", 0))
        if not 0 <= seg < seg_count:
            raise ValueError(f"Lo mo nam ngoai doan tuong: segment={seg} (co {seg_count} doan, dem tu 0)")
        p0 = centerline[seg]
        p1 = centerline[(seg + 1) % len(centerline)]
        length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        width = float(o.get("width", 900))
        start = float(o.get("offset", (length - width) / 2))
        if width <= 0 or start < 0 or start + width > length + 1e-6:
            raise ValueError(
                f"Lo mo khong nam tron trong doan tuong {seg}: offset={start}, width={width}, chieu dai doan={length:.1f}"
            )
        o["segment"], o["a"], o["b"], o["width"] = seg, start, start + width, width
        by_segment.setdefault(seg, []).append(o)
    for seg, items in by_segment.items():
        items.sort(key=lambda o: o["a"])
        for prev, cur in zip(items, items[1:]):
            if cur["a"] < prev["b"] - 1e-6:
                raise ValueError(f"Hai lo mo chong len nhau tren doan tuong {seg}")
    return by_segment


def _face_runs(centerline, face, offset, closed, openings_by_seg) -> list[list[Point]]:
    """Split one wall face into runs, cutting it at every opening."""
    n = len(centerline)
    seg_count = n if closed else n - 1
    runs: list[list[Point]] = [[face[0]]]
    for i in range(seg_count):
        c0 = centerline[i]
        d = _unit(_sub(centerline[(i + 1) % n], c0))
        nrm = _left(d)
        for o in openings_by_seg.get(i, []):
            cut_a = _add(_add(c0, _mul(d, o["a"])), _mul(nrm, offset))
            cut_b = _add(_add(c0, _mul(d, o["b"])), _mul(nrm, offset))
            runs[-1].append(cut_a)
            runs.append([cut_b])
        runs[-1].append(face[(i + 1) % n])
    if closed and len(runs) > 1:
        # The last run ends where the first one starts: join them.
        first = runs.pop(0)
        runs[-1].extend(first[1:])
    return runs


def wall_primitives(
    points,
    thickness: float = 200,
    closed: bool = False,
    justify: str = "center",
    openings: list[dict] | None = None,
    layer: str = LAYER_WALL,
    hatch: str | None = None,
    opening_layer: str = LAYER_OPENING,
    text_height: float = 250,
) -> list[dict]:
    """Primitives for a wall along `points` (centre/left/right line) with doors/windows cut in."""
    centerline = _clean_points(points)
    if closed and len(centerline) > 2 and centerline[0] == centerline[-1]:
        centerline.pop()
    if len(centerline) < 2 or (closed and len(centerline) < 3):
        raise ValueError("Tuong can it nhat 2 diem (tuong kin can 3 diem)")
    thickness = float(thickness)
    if thickness <= 0:
        raise ValueError("Chieu day tuong phai > 0")

    off_l, off_r = _face_offsets(thickness, justify)
    face_l = offset_path(centerline, off_l, closed)
    face_r = offset_path(centerline, off_r, closed)
    by_seg = _normalize_openings(openings, centerline, closed)

    prims: list[dict] = []
    if closed and not by_seg:
        prims.append({"kind": "polyline", "points": [_r(p) for p in face_l], "closed": True, "layer": layer})
        prims.append({"kind": "polyline", "points": [_r(p) for p in face_r], "closed": True, "layer": layer})
    else:
        runs_l = _face_runs(centerline, face_l, off_l, closed, by_seg)
        runs_r = _face_runs(centerline, face_r, off_r, closed, by_seg)
        for run_l, run_r in zip(runs_l, runs_r):
            outline = run_l + list(reversed(run_r))
            prims.append({"kind": "polyline", "points": [_r(p) for p in outline], "closed": True, "layer": layer})
            if hatch:
                prims.append({"kind": "hatch", "target": len(prims) - 1, "pattern": hatch,
                              "scale": 1.0 if hatch.upper() == "SOLID" else max(thickness / 10, 1.0)})

    n = len(centerline)
    for seg, items in by_seg.items():
        c0 = centerline[seg]
        d = _unit(_sub(centerline[(seg + 1) % n], c0))
        for o in items:
            prims.extend(_opening_symbol(o, c0, d, off_l, off_r, opening_layer, text_height))
    return prims


def _opening_symbol(o, c0, d, off_l, off_r, layer, text_height) -> list[dict]:
    kind = str(o.get("type", "door")).lower()
    nrm = _left(d)
    a, b = o["a"], o["b"]
    width = b - a

    def at(t: float, off: float) -> Point:
        return _add(_add(c0, _mul(d, t)), _mul(nrm, off))

    prims: list[dict] = []
    if kind in ("window", "cuaso", "cua_so"):
        thickness = off_l - off_r
        mid = (off_l + off_r) / 2
        for off in (off_l, mid + thickness / 6, mid - thickness / 6, off_r):
            prims.append({"kind": "line", "p1": _r(at(a, off)), "p2": _r(at(b, off)), "layer": layer})
    elif kind in ("door", "cuadi", "cua_di"):
        swing = str(o.get("swing", "left")).lower()
        to_left = swing in ("left", "trai", "in", "vao")
        face = off_l if to_left else off_r
        side = 1.0 if to_left else -1.0
        hinge = str(o.get("hinge", "start")).lower()
        leaves = [(a, b)] if not o.get("double") else [(a, (a + b) / 2), (b, (a + b) / 2)]
        if hinge in ("end", "cuoi") and not o.get("double"):
            leaves = [(b, a)]
        leaf_t = float(o.get("leaf_thickness", min(40.0, width / 20)))
        for h_t, q_t in leaves:
            radius = abs(q_t - h_t)
            hinge_p = at(h_t, face)
            closed_p = at(q_t, face)
            open_p = _add(hinge_p, _mul(nrm, side * radius))
            toward = 1.0 if q_t > h_t else -1.0
            leaf = [hinge_p, open_p, _add(open_p, _mul(d, toward * leaf_t)), _add(hinge_p, _mul(d, toward * leaf_t))]
            prims.append({"kind": "polyline", "points": [_r(p) for p in leaf], "closed": True, "layer": layer})
            a1 = math.degrees(math.atan2(closed_p[1] - hinge_p[1], closed_p[0] - hinge_p[0]))
            a2 = math.degrees(math.atan2(open_p[1] - hinge_p[1], open_p[0] - hinge_p[0]))
            start, end = (a1, a2) if (a2 - a1) % 360 <= 180 else (a2, a1)
            prims.append({"kind": "arc", "center": _r(hinge_p), "radius": radius,
                          "start_angle": round(start % 360, 6), "end_angle": round(end % 360, 6), "layer": layer})
    # kind == "opening": just the gap (jambs come from the wall outline)
    label = o.get("label") or o.get("tag")
    if label:
        far = off_r if str(o.get("swing", "left")).lower() in ("left", "trai", "in", "vao") else off_l
        far += (-1 if far <= 0 else 1) * text_height * 1.5
        p = at((a + b) / 2, far)
        prims.append(_text(p, str(label), text_height, LAYER_TEXT, center=True))
    return prims


# ---------------------------------------------------------------------------
# Grids, columns, labels
# ---------------------------------------------------------------------------


_GRID_LETTERS = [c for c in "ABCDEFGHJKLMNPQRSTUVWXYZ"]  # skip I and O (de nham voi 1, 0)


def _letter(i: int) -> str:
    if i < len(_GRID_LETTERS):
        return _GRID_LETTERS[i]
    return _GRID_LETTERS[i // len(_GRID_LETTERS) - 1] + _GRID_LETTERS[i % len(_GRID_LETTERS)]


def _text(p: Point, text: str, height: float, layer: str, center: bool = False, rotation: float = 0.0) -> dict:
    x, y = p
    if center:
        # Approximate centring (Standard font char width ~0.8h); keeps the API backend-neutral.
        x -= len(text) * height * 0.4
        y -= height / 2
    return {"kind": "text", "insert": [round(x, 6), round(y, 6)], "text": text, "height": height,
            "rotation": rotation, "layer": layer}


def grid_positions(spacings, origin: float = 0.0) -> list[float]:
    pos = [float(origin)]
    for s in spacings or []:
        pos.append(pos[-1] + float(s))
    return pos


def grid_primitives(
    x_spacings,
    y_spacings,
    origin=(0.0, 0.0),
    extension: float = 2000,
    bubble_radius: float = 400,
    text_height: float | None = None,
    x_labels: list[str] | None = None,
    y_labels: list[str] | None = None,
    dimensions: bool = True,
    both_ends: bool = False,
    layer: str = LAYER_GRID,
    dim_layer: str = LAYER_DIM,
) -> list[dict]:
    """Structural grid: vertical axes 1,2,3... and horizontal axes A,B,C... with bubbles and dims."""
    xs = grid_positions(x_spacings, origin[0])
    ys = grid_positions(y_spacings, origin[1])
    th = text_height or bubble_radius * 0.9
    x_labels = x_labels or [str(i + 1) for i in range(len(xs))]
    y_labels = y_labels or [_letter(i) for i in range(len(ys))]
    xmin, xmax, ymin, ymax = xs[0], xs[-1], ys[0], ys[-1]
    prims: list[dict] = []

    for i, x in enumerate(xs):
        prims.append({"kind": "line", "p1": [x, ymin - extension], "p2": [x, ymax + extension], "layer": layer})
        ends = [ymin - extension - bubble_radius] + ([ymax + extension + bubble_radius] if both_ends else [])
        for cy in ends:
            prims.append({"kind": "circle", "center": [x, cy], "radius": bubble_radius, "layer": layer})
            prims.append(_text((x, cy), x_labels[i % len(x_labels)], th, layer, center=True))
    for j, y in enumerate(ys):
        prims.append({"kind": "line", "p1": [xmin - extension, y], "p2": [xmax + extension, y], "layer": layer})
        ends = [xmin - extension - bubble_radius] + ([xmax + extension + bubble_radius] if both_ends else [])
        for cx in ends:
            prims.append({"kind": "circle", "center": [cx, y], "radius": bubble_radius, "layer": layer})
            prims.append(_text((cx, y), y_labels[j % len(y_labels)], th, layer, center=True))

    if dimensions:
        prims.extend(dimension_chain([(x, ymin) for x in xs], "x", ymin - extension * 0.4, dim_layer))
        if len(xs) > 2:
            prims.extend(dimension_chain([(xmin, ymin), (xmax, ymin)], "x", ymin - extension * 0.7, dim_layer))
        prims.extend(dimension_chain([(xmin, y) for y in ys], "y", xmin - extension * 0.4, dim_layer))
        if len(ys) > 2:
            prims.extend(dimension_chain([(xmin, ymin), (xmin, ymax)], "y", xmin - extension * 0.7, dim_layer))
    return prims


def dimension_chain(points, direction: str, at: float, layer: str = LAYER_DIM) -> list[dict]:
    """Continuous dimensions between consecutive points.

    direction "x": horizontal dims, dimension line at y=`at`; "y": vertical dims at x=`at`.
    """
    pts = [(float(p[0]), float(p[1])) for p in points]
    key = 0 if direction == "x" else 1
    pts.sort(key=lambda p: p[key])
    prims = []
    for p, q in zip(pts, pts[1:]):
        if abs(q[key] - p[key]) < 1e-9:
            continue
        mid = (p[key] + q[key]) / 2
        dim_x, dim_y = (mid, at) if direction == "x" else (at, mid)
        prims.append({"kind": "dim", "p1": _r(p), "p2": _r(q), "dim_point": [dim_x, dim_y], "layer": layer})
    return prims


def column_primitives(positions, size_x: float = 220, size_y: float | None = None,
                      fill: str | None = "SOLID", layer: str = LAYER_COLUMN) -> list[dict]:
    size_y = size_y or size_x
    prims: list[dict] = []
    for p in positions:
        x, y = float(p[0]), float(p[1])
        hx, hy = size_x / 2, size_y / 2
        prims.append({"kind": "polyline", "closed": True, "layer": layer,
                      "points": [[x - hx, y - hy], [x + hx, y - hy], [x + hx, y + hy], [x - hx, y + hy]]})
        if fill:
            prims.append({"kind": "hatch", "target": len(prims) - 1, "pattern": fill, "scale": 1.0})
    return prims


def polygon_area(points) -> float:
    pts = _clean_points(points)
    s = 0.0
    for i, p in enumerate(pts):
        q = pts[(i + 1) % len(pts)]
        s += p[0] * q[1] - q[0] * p[1]
    return abs(s) / 2


def polygon_centroid(points) -> Point:
    pts = _clean_points(points)
    a = cx = cy = 0.0
    for i, p in enumerate(pts):
        q = pts[(i + 1) % len(pts)]
        c = p[0] * q[1] - q[0] * p[1]
        a += c
        cx += (p[0] + q[0]) * c
        cy += (p[1] + q[1]) * c
    if abs(a) < 1e-9:
        return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    return (cx / (3 * a), cy / (3 * a))


def room_label_primitives(points, name: str, text_height: float = 300, unit: str = "mm",
                          show_area: bool = True, layer: str = LAYER_TEXT, position=None) -> list[dict]:
    area = polygon_area(points)
    area_m2 = area / 1e6 if unit == "mm" else area / 1e4 if unit == "cm" else area
    c = tuple(position) if position else polygon_centroid(points)
    prims = [_text((c[0], c[1] + text_height * 0.75), name, text_height, layer, center=True)]
    if show_area:
        prims.append(_text((c[0], c[1] - text_height * 0.9), f"S = {area_m2:.2f} m2", text_height * 0.7, layer, center=True))
    return prims


_SIDES = {"bottom": 0, "duoi": 0, "right": 1, "phai": 1, "top": 2, "tren": 2, "left": 3, "trai": 3}


def room_primitives(x: float, y: float, width: float, depth: float, wall_thickness: float = 200,
                    openings: list[dict] | None = None, name: str | None = None, hatch: str | None = None,
                    text_height: float = 300, unit: str = "mm") -> list[dict]:
    """Rectangular room on wall centrelines (x, y = bottom-left axis corner).

    Opening sides: bottom/right/top/left (duoi/phai/tren/trai). `offset` is measured from the
    left end (bottom/top sides) or the bottom end (left/right sides) of the side. swing "in"/"out".
    hinge "start" = the end nearer to that origin.
    """
    x, y, width, depth = float(x), float(y), float(width), float(depth)
    path = [(x, y), (x + width, y), (x + width, y + depth), (x, y + depth)]
    lengths = [width, depth, width, depth]
    converted = []
    for raw in openings or []:
        o = dict(raw)
        side = str(o.get("side", "bottom")).lower()
        if side not in _SIDES:
            raise ValueError(f"side khong hop le: {side} (bottom/right/top/left)")
        seg = _SIDES[side]
        w = float(o.get("width", 900))
        off = float(o.get("offset", (lengths[seg] - w) / 2))
        reversed_side = seg in (2, 3)  # path runs right->left / top->bottom on these sides
        o["segment"] = seg
        o["offset"] = lengths[seg] - off - w if reversed_side else off
        if reversed_side and str(o.get("hinge", "start")).lower() in ("start", "dau", "end", "cuoi"):
            o["hinge"] = "end" if str(o.get("hinge", "start")).lower() in ("start", "dau") else "start"
        swing = str(o.get("swing", "in")).lower()
        o["swing"] = "left" if swing in ("in", "vao", "left", "trai") else "right"  # path is CCW: left = inside
        converted.append(o)
    prims = wall_primitives(path, wall_thickness, closed=True, openings=converted, hatch=hatch,
                            text_height=text_height * 0.8)
    if name:
        t = wall_thickness / 2
        inner = [(x + t, y + t), (x + width - t, y + t), (x + width - t, y + depth - t), (x + t, y + depth - t)]
        prims.extend(room_label_primitives(inner, name, text_height, unit))
    return prims


# ---------------------------------------------------------------------------
# Drawing primitives through a backend
# ---------------------------------------------------------------------------


async def setup_layers(backend: AutoCADBackend, layers: dict[str, dict] | None = None) -> list[dict]:
    results = []
    for name, spec in (layers or DEFAULT_LAYERS).items():
        r = await backend.layer_create(name, spec.get("color", 7), spec.get("linetype", "CONTINUOUS"))
        if r.ok and spec.get("lineweight") is not None:
            await backend.layer_set_properties(name, lineweight=spec["lineweight"])
        results.append({"layer": name, "ok": r.ok, **({"error": r.error} if not r.ok else {})})
    return results


async def draw(backend: AutoCADBackend, prims: list[dict]) -> CommandResult:
    """Draw primitives; returns created handles and any per-item errors."""
    handles: list[str | None] = []
    errors: list[dict] = []
    created = 0
    layered_dims = backend.name in ("ezdxf", "com")
    for i, p in enumerate(prims):
        kind = p["kind"]
        layer = p.get("layer")
        if kind == "polyline":
            r = await backend.create_polyline(p["points"], p.get("closed", False), layer)
        elif kind == "line":
            r = await backend.create_line(p["p1"][0], p["p1"][1], p["p2"][0], p["p2"][1], layer)
        elif kind == "circle":
            r = await backend.create_circle(p["center"][0], p["center"][1], p["radius"], layer)
        elif kind == "arc":
            r = await backend.create_arc(p["center"][0], p["center"][1], p["radius"],
                                         p["start_angle"], p["end_angle"], layer)
        elif kind == "text":
            r = await backend.create_text(p["insert"][0], p["insert"][1], p["text"], p["height"],
                                          p.get("rotation", 0.0), layer)
        elif kind == "dim":
            args = (p["p1"][0], p["p1"][1], p["p2"][0], p["p2"][1], p["dim_point"][0], p["dim_point"][1])
            if layered_dims:
                r = await backend.create_dimension_linear(*args, layer=layer)
            else:
                r = await backend.create_dimension_linear(*args)
        elif kind == "hatch":
            target = handles[p["target"]] if p["target"] < len(handles) else None
            if not target:
                r = CommandResult(ok=False, error="Hatch boundary was not created")
            else:
                r = await backend.create_hatch(target, p.get("pattern", "ANSI31"), p.get("scale", 1.0),
                                               p.get("angle", 0.0))
        else:
            r = CommandResult(ok=False, error=f"Unknown primitive {kind}")
        handle = None
        if r.ok and isinstance(r.payload, dict):
            handle = r.payload.get("handle")
        handles.append(handle if r.ok else None)
        if r.ok:
            created += 1
        else:
            errors.append({"index": i, "kind": kind, "error": r.error})
    return CommandResult(
        ok=not errors,
        payload={"created": created, "handles": [h for h in handles if h], "errors": errors},
        error=None if not errors else f"{len(errors)} doi tuong khong ve duoc",
    )
