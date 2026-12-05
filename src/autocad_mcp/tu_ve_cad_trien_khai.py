"""Tu ve CAD trien khai / Automated construction drawings.

One module that replaces the separate draft scripts (rectangular plan from sketch data,
counter plan + elevation, drawing QA/QC review, PDF markup) with a single, consistent set
of functions:

* Geometry is returned as backend-neutral primitives and drawn through
  ``architecture.draw``, so the SAME call draws live in full AutoCAD (COM), in
  AutoCAD LT (File IPC) or into a DXF file (ezdxf). There is no separate COM code path.
* Dimensions are always checked (segment dimensions vs. overall dimension) before drawing;
  a discrepancy never blocks the drawing, it is reported and written on a non-plotting layer.
* Layer names follow the US National CAD Standard v5 (AIA CAD Layer Guidelines); the
  Vietnamese meaning is kept in each layer's description.
* The QA/QC checklist is data (``QC_RULES``). Rules that can be checked from numbers are
  checked here (``qc_check_layout``); the rest are reviewed by the AI reading the PDFs, and
  the findings come back through ``normalize_findings`` -> ``export_issue_log`` /
  ``markup_pdf``. No second AI provider or API key is needed: the MCP client (Claude) is the
  reviewer.

Units: millimeters. Text on drawings is bilingual (English / Vietnamese).
"""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Layers (NCS v5) / Layer chuan NCS v5
# ---------------------------------------------------------------------------

LAYER_WALL = "A-WALL"
LAYER_GRID = "A-GRID"
LAYER_MODULE = "A-GRID-MODL"  # user-defined minor group: list it in the NCS compliance statement
LAYER_CASEWORK = "A-FLOR-CSWK"
LAYER_CASEWORK_HIDDEN = "A-FLOR-CSWK-HIDD"
LAYER_EQUIPMENT = "A-EQPM-FIXD"
LAYER_ELEV = "A-ELEV-OTLN"
LAYER_DIMS = "A-ANNO-DIMS"
LAYER_TEXT = "A-ANNO-TEXT"
LAYER_NOTE = "A-ANNO-NOTE"
LAYER_NPLT = "A-ANNO-NPLT"  # set to non-plotting: discrepancy warnings never reach a print

LAYERS: dict[str, dict[str, Any]] = {
    LAYER_WALL: {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.5,
                 "desc": "Walls / Tuong"},
    LAYER_GRID: {"color": 1, "linetype": "CENTER", "lineweight": 0.18,
                 "desc": "Grids / Truc dinh vi"},
    LAYER_MODULE: {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.13,
                   "desc": "Module lines / Duong chia module"},
    LAYER_CASEWORK: {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.35,
                     "desc": "Floor: casework / Quay, tu dong tai cho"},
    LAYER_CASEWORK_HIDDEN: {"color": 8, "linetype": "HIDDEN", "lineweight": 0.18,
                            "desc": "Casework: hidden lines / Net khuat cua quay"},
    LAYER_EQUIPMENT: {"color": 5, "linetype": "CONTINUOUS", "lineweight": 0.25,
                      "desc": "Equipment: fixed / Thiet bi co dinh"},
    LAYER_ELEV: {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.35,
                 "desc": "Elevation: outline / Duong bao mat dung"},
    LAYER_DIMS: {"color": 1, "linetype": "CONTINUOUS", "lineweight": 0.18,
                 "desc": "Dimensions / Kich thuoc"},
    LAYER_TEXT: {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.25,
                 "desc": "Text / Chu"},
    LAYER_NOTE: {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.25,
                 "desc": "Notes / Ghi chu"},
    LAYER_NPLT: {"color": 6, "linetype": "CONTINUOUS", "lineweight": 0.18, "plot": False,
                 "desc": "Non-plotting information / Thong tin khong in"},
}

# ---------------------------------------------------------------------------
# QA/QC checklist / Bo tieu chi kiem soat ho so
# ---------------------------------------------------------------------------

CATEGORIES = {
    "2D-3D": ("2D-3D coordination", "Doi chieu 2D - 3D"),
    "2D-MEP": ("2D-MEP coordination", "Doi chieu 2D - MEP"),
    "FUNCTION": ("Functional and operational", "Cong nang va van hanh"),
    "OUTDOOR": ("Outdoor and climate", "Ngoai troi va khi hau"),
    "SPEC": ("Material specifications", "Spec vat lieu"),
}

SEVERITIES = {"High": "Cao", "Medium": "Trung binh", "Low": "Thap"}

# "auto": checked by qc_check_layout from numbers. "review": checked by reading the drawings.
QC_RULES: list[dict[str, Any]] = [
    {"id": "F-01", "category": "FUNCTION", "check": "auto", "severity": "Medium",
     "en": "Parking: compare motorbike and car parking capacity with the total seat count; flag peak-hour shortfall.",
     "vi": "Bai giu xe: doi chieu suc chua xe may / o to voi tong so cho ngoi; canh bao thieu cho gio cao diem."},
    {"id": "F-02", "category": "FUNCTION", "check": "auto", "severity": "High",
     "en": "Toilet rooms: under 50 seats, at least 1 all-gender toilet room; 50-100 seats, at least 2 separate "
           "toilet rooms; over 100 seats, 1 more water closet or urinal for every additional 50 seats.",
     "vi": "WC: duoi 50 khach toi thieu 1 WC chung; 50-100 khach toi thieu 2 WC rieng biet; tren 100 khach, "
           "cu them 50 khach tang them 1 be xi / tieu nam."},
    {"id": "F-03", "category": "FUNCTION", "check": "auto", "severity": "High",
     "en": "Main aisle clear width at least 1200 mm.",
     "vi": "Loi di chinh thong thuy toi thieu 1200 mm."},
    {"id": "F-04", "category": "FUNCTION", "check": "auto", "severity": "Medium",
     "en": "Bar counter: customer-side recess (toe kick or counter overhang) 200-300 mm deep.",
     "vi": "Quay bar: khoang lui chan quay phia khach sau 200-300 mm."},
    {"id": "O-01", "category": "OUTDOOR", "check": "review", "severity": "High",
     "en": "No materials that degrade outdoors (faux leather, foam cushions that absorb water, untreated soft "
           "wood); prefer fixed frames clad in fiber-cement boards (e.g. Conwood), weather-resistant metal or plastic.",
     "vi": "Khong dung vat lieu de hu hong ngoai troi (da simili, dem mut ngam nuoc, go ban); uu tien ket cau "
           "co dinh op Conwood, kim loai / nhua khang thoi tiet."},
    {"id": "O-02", "category": "OUTDOOR", "check": "review", "severity": "Medium",
     "en": "Check sun orientation, sun and rain protection (umbrella, retractable awning, canopy) and drainage.",
     "vi": "Kiem tra huong nang, che chan (du / bat xep / mai che) va thoat nuoc."},
    {"id": "O-03", "category": "OUTDOOR", "check": "review", "severity": "Medium",
     "en": "Ho Chi Minh City: sudden downpours and strong sun; avoid loose cushions that cannot be cleared in time.",
     "vi": "TP.HCM: mua rao bat chot va nang gat; tranh nem roi kho thu don kip."},
    {"id": "C-01", "category": "2D-3D", "check": "review", "severity": "High",
     "en": "Compare issue dates and revisions of the 2D layout, 3D renderings and MEP drawings.",
     "vi": "Doi chieu ngay phat hanh va phien ban cua layout 2D, phoi canh 3D va ban ve MEP."},
    {"id": "C-02", "category": "2D-MEP", "check": "review", "severity": "High",
     "en": "MEP: dedicated 32 A circuit for the espresso machine and large equipment, grounding conductor, "
           "water supply and drainage, grease trap, core-drilling locations, ceiling cassette units, lights and ceiling.",
     "vi": "MEP: tuyen dien CP32 doc lap cho may pha / thiet bi lon, day tiep dia, cap / thoat nuoc, bay mo, "
           "vi tri khoan rut loi, dan lanh cassette, den, tran."},
    {"id": "C-03", "category": "2D-MEP", "check": "review", "severity": "Medium",
     "en": "Surface-mounted wiring must run in color-matched wood trunking.",
     "vi": "Dien di noi phai co hop go tiep mau."},
    {"id": "C-04", "category": "2D-3D", "check": "review", "severity": "Medium",
     "en": "Acoustics: flag reverberation where ceiling, walls and floor are all hard finishes (concrete, glass, "
           "glazed tile, metal) with no sound-absorbing treatment.",
     "vi": "Am hoc: canh bao doi am neu tran / tuong / san 100% vat lieu cung (be tong, kinh, gach bong, kim loai) "
           "ma khong co giai phap tieu am."},
    {"id": "S-01", "category": "SPEC", "check": "review", "severity": "Medium",
     "en": "Wood, stone, glass, metal, fabric and leather must state product code, color and size; no ambiguous callouts.",
     "vi": "Go, da, kinh, kim loai, vai / da phai ghi ro ma, mau sac, quy cach; khong ghi mo ho."},
]

MIN_MAIN_AISLE_MM = 1200.0
RECESS_RANGE_MM = (200.0, 300.0)


def qc_rules(check: str | None = None) -> list[dict[str, Any]]:
    """The checklist, optionally filtered to "auto" or "review" rules."""
    return [r for r in QC_RULES if check is None or r["check"] == check]


# ---------------------------------------------------------------------------
# Dimension check / Kiem tra kich thuoc
# ---------------------------------------------------------------------------


def validate_chain(overall_mm: float, segments_mm: list[float], tolerance_mm: float = 2.0,
                   label: str = "") -> dict[str, Any]:
    """Check that segment dimensions add up to the overall dimension (within tolerance)."""
    overall = float(overall_mm)
    segs = [float(s) for s in segments_mm or []]
    if any(s <= 0 for s in segs):
        raise ValueError("Segment dimensions must be > 0 / Kich thuoc thanh phan phai > 0")
    total = round(sum(segs), 2)
    diff = round(overall - total, 2)
    ok = abs(diff) <= float(tolerance_mm)
    out: dict[str, Any] = {
        "valid": ok,
        "overall_mm": overall,
        "sum_segments_mm": total,
        "difference_mm": diff,
        "tolerance_mm": float(tolerance_mm),
    }
    if not ok:
        prefix = f"{label}: " if label else ""
        out["warning_en"] = (f"{prefix}DIMENSIONAL DISCREPANCY: overall dimension {_fmt(overall)} mm, "
                             f"sum of segment dimensions {_fmt(total)} mm (difference {diff:+g} mm).")
        out["warning_vi"] = (f"{prefix}LECH KICH THUOC: kich thuoc phu bi {_fmt(overall)} mm, "
                             f"tong kich thuoc thanh phan {_fmt(total)} mm (chenh lech {diff:+g} mm).")
    return out


def _fmt(v: float) -> str:
    return f"{v:g}"


# ---------------------------------------------------------------------------
# Primitive helpers (same format as architecture.py)
# ---------------------------------------------------------------------------


def _rect(x: float, y: float, w: float, d: float, layer: str) -> dict:
    return {"kind": "polyline", "closed": True, "layer": layer,
            "points": [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}


def _line(p1, p2, layer: str) -> dict:
    return {"kind": "line", "p1": [float(p1[0]), float(p1[1])], "p2": [float(p2[0]), float(p2[1])],
            "layer": layer}


def _text(x: float, y: float, text: str, height: float, layer: str) -> dict:
    return {"kind": "text", "insert": [float(x), float(y)], "text": text, "height": float(height),
            "rotation": 0.0, "layer": layer}


def _dim(p1, p2, dim_point, layer: str = LAYER_DIMS) -> dict:
    return {"kind": "dim", "p1": [float(p1[0]), float(p1[1])], "p2": [float(p2[0]), float(p2[1])],
            "dim_point": [float(dim_point[0]), float(dim_point[1])], "layer": layer}


def _chain_dims(origin: float, segments: list[float], fixed: float, at: float, direction: str) -> list[dict]:
    """Continuous dimensions for segments starting at `origin` along x (or y)."""
    prims = []
    pos = origin
    for s in segments:
        a, b = pos, pos + s
        if direction == "x":
            prims.append(_dim((a, fixed), (b, fixed), ((a + b) / 2, at)))
        else:
            prims.append(_dim((fixed, a), (fixed, b), (at, (a + b) / 2)))
        pos = b
    return prims


def _notes_block(x: float, y: float, warnings: list[str], notes: list[str], text_height: float) -> list[dict]:
    """Warnings (non-plotting) then numbered bilingual notes, stacked downward from (x, y)."""
    prims = []
    step = text_height * 1.7
    for w in warnings:
        prims.append(_text(x, y, w, text_height, LAYER_NPLT))
        y -= step
    for i, n in enumerate(notes, start=1):
        prims.append(_text(x, y, f"NOTE / GHI CHU {i}: {n}", text_height, LAYER_NOTE))
        y -= step
    return prims


# ---------------------------------------------------------------------------
# 1. Rectangular plan from sketch data / Mat bang chu nhat tu so lieu phac thao
# ---------------------------------------------------------------------------


def sketch_plan(
    width_mm: float,
    depth_mm: float,
    wall_thickness_mm: float = 110.0,
    segments_x_mm: list[float] | None = None,
    segments_y_mm: list[float] | None = None,
    notes: list[str] | None = None,
    origin: tuple[float, float] = (0.0, 0.0),
    element: str = "wall",
    tolerance_mm: float = 2.0,
    text_height: float = 120.0,
    dimensions: bool = True,
) -> tuple[list[dict], dict[str, Any]]:
    """Rectangle (outer face + inner face), module lines, dimension strings, warnings and notes.

    element: "wall" (A-WALL) or "counter" (A-FLOR-CSWK) - a bar counter is casework, not a wall.
    Returns (primitives, report).
    """
    w, d, t = float(width_mm), float(depth_mm), float(wall_thickness_mm)
    if w <= 0 or d <= 0:
        raise ValueError("Width and depth must be > 0 / Chieu rong va chieu sau phai > 0")
    if t < 0 or (t > 0 and (2 * t >= w or 2 * t >= d)):
        raise ValueError("Wall thickness too large for this size / Do day tuong qua lon so voi kich thuoc")
    layer = {"wall": LAYER_WALL, "counter": LAYER_CASEWORK}.get(element)
    if layer is None:
        raise ValueError("element must be 'wall' or 'counter'")
    ox, oy = float(origin[0]), float(origin[1])
    segs_x = [float(s) for s in segments_x_mm or []]
    segs_y = [float(s) for s in segments_y_mm or []]

    checks: dict[str, Any] = {}
    warnings_en: list[str] = []
    warnings_vi: list[str] = []
    for key, overall, segs in (("x", w, segs_x), ("y", d, segs_y)):
        if segs:
            label = "X direction / Phuong X" if key == "x" else "Y direction / Phuong Y"
            c = validate_chain(overall, segs, tolerance_mm, label)
            checks[key] = c
            if not c["valid"]:
                warnings_en.append(c["warning_en"])
                warnings_vi.append(c["warning_vi"])

    prims: list[dict] = [_rect(ox, oy, w, d, layer)]
    if t > 0:
        prims.append(_rect(ox + t, oy + t, w - 2 * t, d - 2 * t, layer))

    # Module lines stop at the inner face instead of crossing the wall.
    pos = ox
    for s in segs_x[:-1]:
        pos += s
        if ox + t < pos < ox + w - t:
            prims.append(_line((pos, oy + t), (pos, oy + d - t), LAYER_MODULE))
    pos = oy
    for s in segs_y[:-1]:
        pos += s
        if oy + t < pos < oy + d - t:
            prims.append(_line((ox + t, pos), (ox + w - t, pos), LAYER_MODULE))

    if dimensions:
        gap = max(text_height * 4, 400.0)
        if segs_x:
            prims += _chain_dims(ox, segs_x, oy, oy - gap, "x")
        prims.append(_dim((ox, oy), (ox + w, oy), (ox + w / 2, oy - 2 * gap)))
        if segs_y:
            prims += _chain_dims(oy, segs_y, ox, ox - gap, "y")
        prims.append(_dim((ox, oy), (ox, oy + d), (ox - 2 * gap, oy + d / 2)))
        notes_y = oy - 3 * gap
    else:
        notes_y = oy - 400.0

    warn_lines = [x for pair in zip(warnings_en, warnings_vi) for x in pair]
    prims += _notes_block(ox, notes_y, warn_lines, list(notes or []), text_height)

    report = {
        "status": "created_with_warnings" if warnings_en else "ok",
        "element": element,
        "layer": layer,
        "dimensions_mm": {"width": w, "depth": d, "wall_thickness": t},
        "checks": checks,
        "warnings_en": warnings_en,
        "warnings_vi": warnings_vi,
    }
    return prims, report


# ---------------------------------------------------------------------------
# 2. Counter modules: plan + elevation / Module quay: mat bang + mat dung
# ---------------------------------------------------------------------------

RECESS_TYPES = {
    # type: (English, Vietnamese, default depth, default height)
    "toe_kick": ("toe kick", "khoang lui chan quay (de mui chan)", 100.0, 100.0),
    "overhang": ("counter overhang", "phan dua mat quay (cho khach ngoi)", 250.0, None),
    "none": ("no recess", "khong lui", 0.0, 0.0),
}

_SIDES = ("front", "back", "left", "right")


def counter_modules(
    modules: list[dict[str, Any]],
    elevation_offset_mm: float = 4000.0,
    text_height: float = 100.0,
    top_thickness_mm: float = 40.0,
    dimensions: bool = True,
) -> tuple[list[dict], dict[str, Any]]:
    """Plan and front elevation for each counter module.

    Module keys: code, name_en, name_vi, x_mm, y_mm (lower-left corner in plan), w_mm (length),
    d_mm (depth), h_mm (height), customer_side (front|back|left|right, default front = the
    lower edge in plan), recess_type (toe_kick|overhang|none), recess_depth_mm,
    recess_height_mm (toe kick height; for an overhang it defaults to the space under the top).

    The recess is drawn on the customer side only. Its depth (plan) and height (elevation) are
    separate values - the draft scripts used one number for both.
    """
    if not modules:
        raise ValueError("No modules / Chua co module nao")
    prims: list[dict] = []
    issues: list[dict] = []
    lowest_y = min(float(m["y_mm"]) for m in modules)
    elev_base = lowest_y - float(elevation_offset_mm)

    for i, m in enumerate(modules):
        code = str(m.get("code") or f"M{i + 1}")
        name_en = str(m.get("name_en") or m.get("name") or "Counter")
        name_vi = str(m.get("name_vi") or "")
        x, y = float(m["x_mm"]), float(m["y_mm"])
        w, d, h = float(m["w_mm"]), float(m["d_mm"]), float(m["h_mm"])
        if min(w, d, h) <= 0:
            raise ValueError(f"{code}: w, d, h must be > 0")
        side = str(m.get("customer_side", "front")).lower()
        if side not in _SIDES:
            raise ValueError(f"{code}: customer_side must be one of {_SIDES}")
        rtype = str(m.get("recess_type", "overhang")).lower()
        if rtype not in RECESS_TYPES:
            raise ValueError(f"{code}: recess_type must be one of {tuple(RECESS_TYPES)}")
        r_en, r_vi, r_depth_default, r_height_default = RECESS_TYPES[rtype]
        r_depth = float(m.get("recess_depth_mm", r_depth_default))
        r_height = m.get("recess_height_mm", r_height_default)
        r_height = float(h - top_thickness_mm if r_height is None else r_height)
        across = d if side in ("front", "back") else w
        if r_depth >= across:
            raise ValueError(f"{code}: recess depth {r_depth:g} mm >= counter depth {across:g} mm")
        if not 0 <= r_height < h:
            raise ValueError(f"{code}: recess height must be between 0 and the counter height")

        # Plan: outline + hidden recess line on the customer side only.
        prims.append(_rect(x, y, w, d, LAYER_CASEWORK))
        if r_depth > 0:
            if side == "front":
                prims.append(_line((x, y + r_depth), (x + w, y + r_depth), LAYER_CASEWORK_HIDDEN))
            elif side == "back":
                prims.append(_line((x, y + d - r_depth), (x + w, y + d - r_depth), LAYER_CASEWORK_HIDDEN))
            elif side == "left":
                prims.append(_line((x + r_depth, y), (x + r_depth, y + d), LAYER_CASEWORK_HIDDEN))
            else:
                prims.append(_line((x + w - r_depth, y), (x + w - r_depth, y + d), LAYER_CASEWORK_HIDDEN))
        label = f"{code}: {name_en}" + (f" / {name_vi}" if name_vi else "")
        prims.append(_text(x + text_height, y + d / 2, label, text_height, LAYER_TEXT))
        prims.append(_text(x + text_height, y + d / 2 - text_height * 1.6,
                           f"{w:g} x {d:g} mm, H {h:g} mm", text_height * 0.8, LAYER_TEXT))

        # Front elevation (seen from the customer side), all on one baseline.
        ex, ey = x, elev_base
        prims.append(_rect(ex, ey, w, h, LAYER_ELEV))
        prims.append(_line((ex, ey + h - top_thickness_mm), (ex + w, ey + h - top_thickness_mm), LAYER_ELEV))
        if rtype == "toe_kick" and r_height > 0:
            prims.append(_line((ex, ey + r_height), (ex + w, ey + r_height), LAYER_ELEV))
        prims.append(_text(ex, ey + h + text_height * 1.5,
                           f"ELEVATION / MAT DUNG {code} - {name_en}", text_height, LAYER_TEXT))
        if r_depth > 0:
            prims.append(_text(ex, ey - text_height * 2.5,
                               f"{r_en.capitalize()} {r_depth:g} mm deep"
                               + (f", {r_height:g} mm high" if rtype == "toe_kick" else "")
                               + f" / {r_vi.capitalize()} sau {r_depth:g} mm",
                               text_height * 0.8, LAYER_TEXT))
        if dimensions:
            prims.append(_dim((ex, ey), (ex + w, ey), (ex + w / 2, ey - text_height * 5)))
            prims.append(_dim((ex + w, ey), (ex + w, ey + h), (ex + w + text_height * 5, ey + h / 2)))

        lo, hi = RECESS_RANGE_MM
        if rtype != "none" and not lo <= r_depth <= hi:
            issues.append(_auto_issue(
                "F-04", f"{code} ({name_en})",
                f"Customer-side {r_en} is {r_depth:g} mm deep; the checklist requires {lo:g}-{hi:g} mm.",
                f"{r_vi.capitalize()} phia khach sau {r_depth:g} mm; tieu chi yeu cau {lo:g}-{hi:g} mm.",
                f"Set the recess depth to {lo:g}-{hi:g} mm.",
                f"Chinh do sau khoang lui ve {lo:g}-{hi:g} mm."))

    return prims, {"modules": len(modules), "elevation_baseline_y": elev_base, "issues": issues}


# ---------------------------------------------------------------------------
# 3. Rule checks from numbers / Kiem tra tu so lieu
# ---------------------------------------------------------------------------


def _auto_issue(rule_id: str, location: str, desc_en: str, desc_vi: str, rec_en: str, rec_vi: str,
                severity: str | None = None) -> dict[str, Any]:
    rule = next(r for r in QC_RULES if r["id"] == rule_id)
    return {
        "issue_id": rule_id,
        "rule_id": rule_id,
        "category": rule["category"],
        "severity": severity or rule["severity"],
        "sheet_ref": "",
        "page": None,
        "location": location,
        "description_en": desc_en,
        "description_vi": desc_vi,
        "recommendation_en": rec_en,
        "recommendation_vi": rec_vi,
    }


def required_toilets(seats: int) -> dict[str, Any]:
    """Minimum toilet provision from the checklist (rule F-02)."""
    seats = int(seats)
    if seats < 50:
        return {"rooms": 1, "separate": False, "extra_fixtures": 0}
    if seats <= 100:
        return {"rooms": 2, "separate": True, "extra_fixtures": 0}
    return {"rooms": 2, "separate": True, "extra_fixtures": math.ceil((seats - 100) / 50)}


def qc_check_layout(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Check the numeric rules. data keys (all optional):
    seats_total, toilet_rooms, toilets_separate (bool), extra_fixtures (WC/urinals beyond 2 rooms),
    aisles: [{name, clear_width_mm}], counters: [{code, recess_type, recess_depth_mm}],
    parking: {motorbike, car, seats_per_motorbike?: 1.5, seats_per_car?: 4}
    """
    issues: list[dict[str, Any]] = []

    seats = data.get("seats_total")
    if seats is not None and data.get("toilet_rooms") is not None:
        need = required_toilets(seats)
        rooms = int(data["toilet_rooms"])
        separate = bool(data.get("toilets_separate", rooms >= 2))
        extra = int(data.get("extra_fixtures", 0))
        short = rooms < need["rooms"] or (need["separate"] and not separate) or extra < need["extra_fixtures"]
        if short:
            issues.append(_auto_issue(
                "F-02", "Toilet rooms / Khu WC",
                f"{seats} seats need {need['rooms']} toilet room(s)"
                + (" (separate male/female)" if need["separate"] else "")
                + (f" plus {need['extra_fixtures']} extra water closet(s) or urinal(s)" if need["extra_fixtures"] else "")
                + f"; the layout has {rooms} room(s), {extra} extra fixture(s).",
                f"{seats} khach can {need['rooms']} WC" + (" rieng biet" if need["separate"] else "")
                + (f" va them {need['extra_fixtures']} be xi / tieu nam" if need["extra_fixtures"] else "")
                + f"; layout co {rooms} WC, {extra} thiet bi them.",
                "Add toilet provision to meet the checklist.", "Bo sung WC theo tieu chi."))

    for a in data.get("aisles", []) or []:
        wdt = float(a["clear_width_mm"])
        if wdt < MIN_MAIN_AISLE_MM:
            name = str(a.get("name", "Main aisle / Loi di chinh"))
            issues.append(_auto_issue(
                "F-03", name,
                f"Main aisle clear width is {wdt:g} mm; minimum {MIN_MAIN_AISLE_MM:g} mm.",
                f"Loi di chinh thong thuy {wdt:g} mm; toi thieu {MIN_MAIN_AISLE_MM:g} mm.",
                f"Widen the aisle by {MIN_MAIN_AISLE_MM - wdt:g} mm.",
                f"Mo rong loi di them {MIN_MAIN_AISLE_MM - wdt:g} mm."))

    lo, hi = RECESS_RANGE_MM
    for c in data.get("counters", []) or []:
        depth = float(c.get("recess_depth_mm", 0))
        if not lo <= depth <= hi:
            rtype = str(c.get("recess_type", "overhang"))
            r_en, r_vi = RECESS_TYPES.get(rtype, RECESS_TYPES["overhang"])[:2]
            issues.append(_auto_issue(
                "F-04", str(c.get("code", "Counter / Quay")),
                f"Customer-side {r_en} is {depth:g} mm deep; the checklist requires {lo:g}-{hi:g} mm.",
                f"{r_vi.capitalize()} phia khach sau {depth:g} mm; tieu chi yeu cau {lo:g}-{hi:g} mm.",
                f"Set the recess depth to {lo:g}-{hi:g} mm.", f"Chinh do sau ve {lo:g}-{hi:g} mm."))

    park = data.get("parking")
    if seats is not None and park:
        cap = (float(park.get("motorbike", 0)) * float(park.get("seats_per_motorbike", 1.5))
               + float(park.get("car", 0)) * float(park.get("seats_per_car", 4)))
        if cap < float(seats):
            issues.append(_auto_issue(
                "F-01", "Parking / Bai giu xe",
                f"Parking serves about {cap:g} guests at peak against {seats} seats.",
                f"Bai xe phuc vu khoang {cap:g} khach gio cao diem so voi {seats} cho ngoi.",
                "Add parking or plan off-site parking for peak hours.",
                "Bo sung cho giu xe hoac phuong an giu xe ngoai gio cao diem."))

    for n, issue in enumerate(issues, start=1):
        issue["issue_id"] = f"QC-A{n:02d}"
    return issues


# ---------------------------------------------------------------------------
# 4. Issue log / Danh muc loi
# ---------------------------------------------------------------------------

_KEY_ALIASES = {
    "ma_loi": "issue_id", "nhom": "category", "muc_do": "severity", "nguon_va_trang": "sheet_ref",
    "vi_tri_chi_tiet": "location", "mo_ta_loi_va_xung_dot": "description_vi",
    "de_xuat_khac_phuc": "recommendation_vi", "page_num": "page", "description": "description_en",
    "recommendation": "recommendation_en",
}
_SEVERITY_ALIASES = {"cao": "High", "high": "High", "trung_binh": "Medium", "trung binh": "Medium",
                     "medium": "Medium", "thap": "Low", "low": "Low"}
_CATEGORY_ALIASES = {"2d-3d": "2D-3D", "2d-mep": "2D-MEP", "cong_nang": "FUNCTION", "function": "FUNCTION",
                     "khi_hau_outdoor": "OUTDOOR", "outdoor": "OUTDOOR", "spec_vat_lieu": "SPEC", "spec": "SPEC"}

ISSUE_COLUMNS = [
    ("issue_id", "Issue No. / Ma loi"),
    ("category", "Category / Nhom"),
    ("severity", "Severity / Muc do"),
    ("sheet_ref", "Source and sheet / Nguon va to ban ve"),
    ("page", "PDF page / Trang PDF"),
    ("location", "Location / Vi tri"),
    ("description_en", "Description (EN)"),
    ("description_vi", "Mo ta (VI)"),
    ("recommendation_en", "Recommended action (EN)"),
    ("recommendation_vi", "De xuat khac phuc (VI)"),
    ("rule_id", "Checklist rule / Tieu chi"),
]


def _page_from_ref(ref: str) -> int | None:
    m = re.search(r"(?:tr|p|page|trang)\.?\s*(\d+)", ref or "", re.IGNORECASE)
    return int(m.group(1)) if m else None


def normalize_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Accept English or the draft's Vietnamese keys; return one consistent English-keyed list.

    Each finding needs a single PDF page for markup: `page` (1-based). If only a page range
    such as "HSKT_2D tr.6-8" is given, the first page is used and `page_assumed` is set.
    """
    out = []
    for n, raw in enumerate(findings or [], start=1):
        f: dict[str, Any] = {}
        for k, v in raw.items():
            f[_KEY_ALIASES.get(k, k)] = v
        f["severity"] = _SEVERITY_ALIASES.get(str(f.get("severity", "Medium")).strip().lower(), "Medium")
        cat = str(f.get("category", "")).strip()
        f["category"] = _CATEGORY_ALIASES.get(cat.lower(), cat or "FUNCTION")
        f.setdefault("issue_id", f"QC-{n:02d}")
        page = f.get("page")
        if page in (None, ""):
            guess = _page_from_ref(str(f.get("sheet_ref", "")))
            f["page"] = guess
            f["page_assumed"] = guess is not None
        else:
            f["page"] = int(page)
        for col, _ in ISSUE_COLUMNS:
            f.setdefault(col, "" if col != "page" else None)
        out.append(f)
    return out


def export_issue_log(findings: list[dict[str, Any]], out_json: str, out_table: str | None = None) -> dict:
    """Write the issue log to JSON and to Excel (.xlsx, bilingual headers) or CSV."""
    rows = normalize_findings(findings)
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    result: dict[str, Any] = {"count": len(rows), "json": str(out_json)}
    if not out_table:
        return result
    Path(out_table).parent.mkdir(parents=True, exist_ok=True)
    headers = ["No. / STT"] + [h for _, h in ISSUE_COLUMNS]
    table = [[i] + [r.get(c) for c, _ in ISSUE_COLUMNS] for i, r in enumerate(rows, start=1)]
    if out_table.lower().endswith(".xlsx"):
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font
        except ImportError as exc:
            raise RuntimeError("openpyxl is not installed; use a .csv path or run the installer again") from exc
        wb = Workbook()
        ws = wb.active
        ws.title = "Issue log"
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in table:
            ws.append(row)
        ws.freeze_panes = "A2"
        wb.save(out_table)
    else:
        with open(out_table, "w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel opens UTF-8 correctly
            writer = csv.writer(fh)
            writer.writerow(headers)
            writer.writerows(table)
    result["table"] = str(out_table)
    return result


# ---------------------------------------------------------------------------
# 5. PDF markup / Ghi chu len PDF
# ---------------------------------------------------------------------------

_SEVERITY_COLORS = {"High": (0.82, 0.12, 0.12), "Medium": (0.85, 0.45, 0.05), "Low": (0.10, 0.38, 0.72)}


def markup_pdf(input_pdf: str, output_pdf: str, findings: list[dict[str, Any]]) -> dict[str, Any]:
    """Add each issue to the PDF as real PDF comments (annotations), not drawn-in graphics.

    A finding with `box` [x0, y0, x1, y1] (PDF points, origin top-left) gets a colored highlight
    box carrying the comment; otherwise a comment note is stacked in the right margin. Reviewers
    can then reply to, move, hide or close each comment in Acrobat. Comment text is Unicode, so
    Vietnamese needs no embedded font.
    """
    try:
        import pymupdf as fitz
    except ImportError as exc:
        raise RuntimeError("PyMuPDF is not installed; run the installer again") from exc

    rows = normalize_findings(findings)
    doc = fitz.open(input_pdf)
    placed, skipped = 0, []
    margin_y: dict[int, float] = {}
    for f in rows:
        page_no = f.get("page")
        if not page_no or not 1 <= int(page_no) <= len(doc):
            skipped.append({"issue_id": f["issue_id"], "reason": f"page {page_no!r} not in PDF"})
            continue
        page = doc[int(page_no) - 1]
        color = _SEVERITY_COLORS.get(f["severity"], _SEVERITY_COLORS["Medium"])
        title = f"{f['issue_id']} ({f['severity']} / {SEVERITIES.get(f['severity'], '')})"
        parts = [f.get("location", "")]
        for key in ("description_en", "description_vi", "recommendation_en", "recommendation_vi"):
            if f.get(key):
                parts.append(str(f[key]))
        content = "\n".join(p for p in parts if p)
        box = f.get("box") or f.get("box_rect")
        if isinstance(box, (list, tuple)) and len(box) == 4:
            annot = page.add_rect_annot(fitz.Rect(box))
            annot.set_colors(stroke=color)
            annot.set_border(width=1.5)
        else:
            y = margin_y.get(page.number, 24.0)
            annot = page.add_text_annot(fitz.Point(page.rect.width - 30, y), content, icon="Comment")
            annot.set_colors(stroke=color)
            margin_y[page.number] = y + 26.0
        annot.set_info(title=title, content=content, subject=f.get("category", ""))
        annot.update()
        placed += 1
    Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_pdf, garbage=3, deflate=True)
    doc.close()
    return {"output_pdf": str(output_pdf), "comments": placed, "skipped": skipped}


# ---------------------------------------------------------------------------
# Drawing through a backend / Ve qua backend (COM, File IPC, ezdxf)
# ---------------------------------------------------------------------------


async def setup(backend) -> list[dict[str, Any]]:
    """Create the NCS layers, set descriptions and make A-ANNO-NPLT non-plotting."""
    from autocad_mcp import architecture as arch

    results = await arch.setup_layers(backend, LAYERS)
    for r in results:
        spec = LAYERS[r["layer"]]
        if r["ok"]:
            extra = await backend.layer_set_extras(r["layer"], plottable=spec.get("plot"),
                                                   description=spec.get("desc"))
            if not extra.ok:
                r["extras_error"] = extra.error
    return results


async def draw(backend, prims: list[dict], output_dxf: str | None = None):
    """Draw primitives, then optionally save the drawing as DXF."""
    from autocad_mcp import architecture as arch

    result = await arch.draw(backend, prims)
    if output_dxf:
        Path(output_dxf).parent.mkdir(parents=True, exist_ok=True)
        saved = await backend.drawing_save_as_dxf(output_dxf)
        result.payload["output_dxf"] = output_dxf if saved.ok else None
        if not saved.ok:
            result.payload.setdefault("errors", []).append({"kind": "save_dxf", "error": saved.error})
            result.ok = False
    return result
