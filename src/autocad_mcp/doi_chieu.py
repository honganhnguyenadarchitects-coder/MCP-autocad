"""Doi chieu hinh mau — check what was drawn against the reference table.

Claude Code writes the expected geometry (read from the reference picture/PDF/notes)
as a small table, draws, then calls ``verify``. The drawing is read back (bounding
boxes, block names, rotation) and every item is compared with the table:

  khop  — matches within the tolerance
  lech  — found, but position/size/rotation/block differs
  thieu — nothing in the drawing matches the item
  thua  — an entity on the checked layers that is not in the table (an added detail)

Pure Python except the read-back helpers; all lengths in drawing units (mm).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

# COM ObjectName -> DXF type, so specs can use the same names on every backend.
_COM_TYPES = {
    "ACDBLINE": "LINE",
    "ACDBPOLYLINE": "LWPOLYLINE",
    "ACDB2DPOLYLINE": "POLYLINE",
    "ACDBCIRCLE": "CIRCLE",
    "ACDBARC": "ARC",
    "ACDBELLIPSE": "ELLIPSE",
    "ACDBBLOCKREFERENCE": "INSERT",
    "ACDBTEXT": "TEXT",
    "ACDBMTEXT": "MTEXT",
    "ACDBHATCH": "HATCH",
    "ACDBLEADER": "LEADER",
}

DEFAULT_IGNORE_TYPES = ["DIMENSION"]

TEMPLATE = {
    "tolerance_mm": 1,
    "layers": ["A-FLOR-CSWK"],
    "allow_extra": False,
    "items": [
        {"name": "Quay truoc (POS)", "type": "INSERT", "block": "POS-2170",
         "x": 0, "y": 0, "w": 2170, "h": 650, "rotation": 0},
        {"name": "Quay sau", "type": "INSERT", "block": "BACK-2170",
         "bbox": [0, 1550, 2170, 2150]},
    ],
    "gaps": [
        {"name": "Loi di giua quay truoc va quay sau", "a": "Quay truoc (POS)",
         "b": "Quay sau", "axis": "y", "min_mm": 900},
    ],
}


def normalize_type(raw: str) -> str:
    t = (raw or "").upper()
    if t in _COM_TYPES:
        return _COM_TYPES[t]
    if "DIMENSION" in t:
        return "DIMENSION"
    return t[4:] if t.startswith("ACDB") else t


def _r(v: float) -> float:
    return round(float(v), 3)


# ---------------------------------------------------------------- read back


def extents_from_doc(doc, layer: str | None = None) -> list[dict]:
    """Read model space of an ezdxf document back as plain records."""
    from ezdxf import bbox

    out = []
    for e in doc.modelspace():
        lay = e.dxf.get("layer", "0")
        if layer and lay != layer:
            continue
        rec: dict[str, Any] = {"handle": e.dxf.handle, "type": normalize_type(e.dxftype()),
                               "layer": lay}
        try:
            box = bbox.extents([e], fast=True)
            if box.has_data:
                rec["bbox"] = [_r(box.extmin.x), _r(box.extmin.y), _r(box.extmax.x), _r(box.extmax.y)]
        except Exception:
            pass
        kind = rec["type"]
        if kind == "INSERT":
            rec["block"] = e.dxf.name
            rec["insert"] = [_r(e.dxf.insert.x), _r(e.dxf.insert.y)]
            rec["rotation"] = _r(e.dxf.get("rotation", 0.0))
            rec["scale"] = [_r(e.dxf.get("xscale", 1.0)), _r(e.dxf.get("yscale", 1.0))]
        elif kind == "LINE":
            s, t = e.dxf.start, e.dxf.end
            rec["start"], rec["end"] = [_r(s.x), _r(s.y)], [_r(t.x), _r(t.y)]
            rec["length"] = _r(math.hypot(t.x - s.x, t.y - s.y))
        elif kind == "LWPOLYLINE":
            rec["closed"] = bool(e.closed)
            rec["points"] = [[_r(p[0]), _r(p[1])] for p in e.get_points("xy")]
        elif kind in ("CIRCLE", "ARC"):
            rec["center"] = [_r(e.dxf.center.x), _r(e.dxf.center.y)]
            rec["radius"] = _r(e.dxf.radius)
        elif kind in ("TEXT", "MTEXT"):
            rec["text"] = e.dxf.get("text", "") if kind == "TEXT" else e.text
        out.append(rec)
    return out


def extents_from_dxf(path: str, layer: str | None = None) -> list[dict]:
    import ezdxf

    return extents_from_doc(ezdxf.readfile(path), layer)


def extents_from_com(model_space, layer: str | None = None) -> list[dict]:
    """Read model space of a live AutoCAD (COM) back as plain records."""
    out = []
    for i in range(model_space.Count):
        e = model_space.Item(i)
        lay = e.Layer
        if layer and lay != layer:
            continue
        rec: dict[str, Any] = {"handle": e.Handle, "type": normalize_type(e.ObjectName),
                               "layer": lay}
        try:
            lo, hi = e.GetBoundingBox()
            rec["bbox"] = [_r(lo[0]), _r(lo[1]), _r(hi[0]), _r(hi[1])]
        except Exception:
            pass
        kind = rec["type"]
        try:
            if kind == "INSERT":
                rec["block"] = getattr(e, "EffectiveName", None) or e.Name
                ins = e.InsertionPoint
                rec["insert"] = [_r(ins[0]), _r(ins[1])]
                rec["rotation"] = _r(math.degrees(e.Rotation))
                rec["scale"] = [_r(e.XScaleFactor), _r(e.YScaleFactor)]
            elif kind == "LINE":
                s, t = e.StartPoint, e.EndPoint
                rec["start"], rec["end"] = [_r(s[0]), _r(s[1])], [_r(t[0]), _r(t[1])]
                rec["length"] = _r(e.Length)
            elif kind == "LWPOLYLINE":
                c = list(e.Coordinates)
                rec["closed"] = bool(e.Closed)
                rec["points"] = [[_r(c[k]), _r(c[k + 1])] for k in range(0, len(c) - 1, 2)]
            elif kind in ("CIRCLE", "ARC"):
                c = e.Center
                rec["center"] = [_r(c[0]), _r(c[1])]
                rec["radius"] = _r(e.Radius)
            elif kind in ("TEXT", "MTEXT"):
                rec["text"] = e.TextString
        except Exception:
            pass
        out.append(rec)
    return out


# ------------------------------------------------------------------ compare


def _expected_bbox(item: dict) -> list[float] | None:
    if "bbox" in item:
        x0, y0, x1, y1 = (float(v) for v in item["bbox"])
        return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    if all(k in item for k in ("x", "y", "w", "h")):
        x, y, w, h = (float(item[k]) for k in ("x", "y", "w", "h"))
        return [x, y, x + w, y + h]
    return None


def _angle_diff(a: float, b: float) -> float:
    d = (float(a) - float(b)) % 360.0
    return min(d, 360.0 - d)


def _candidate_ok(item: dict, ent: dict) -> bool:
    if item.get("handle"):
        return str(ent.get("handle", "")).upper() == str(item["handle"]).upper()
    if item.get("type") and normalize_type(item["type"]) != ent.get("type"):
        return False
    if item.get("layer") and item["layer"] != ent.get("layer"):
        return False
    return True


def _compare(item: dict, ent: dict, tol: float) -> tuple[list[str], dict]:
    problems: list[str] = []
    detail: dict[str, Any] = {"handle": ent.get("handle"), "actual_bbox": ent.get("bbox")}
    exp = _expected_bbox(item)
    act = ent.get("bbox")
    if exp is not None:
        if act is None:
            problems.append("khong doc duoc bounding box / bounding box unreadable")
        else:
            d = [_r(act[k] - exp[k]) for k in range(4)]
            size = [_r((act[2] - act[0]) - (exp[2] - exp[0])), _r((act[3] - act[1]) - (exp[3] - exp[1]))]
            detail["delta_bbox"] = d
            detail["delta_size_wh"] = size
            if any(abs(v) > tol for v in size):
                problems.append(f"sai kich thuoc rong/sau {size[0]:+g}/{size[1]:+g} mm "
                                f"(wrong size)")
            elif any(abs(v) > tol for v in d):
                problems.append(f"sai vi tri dx {d[0]:+g}, dy {d[1]:+g} mm (wrong position)")
    if item.get("block") and str(item["block"]).upper() != str(ent.get("block", "")).upper():
        problems.append(f"sai block: ve '{ent.get('block')}', mau '{item['block']}' (wrong block)")
    if "rotation" in item and "rotation" in ent:
        da = _angle_diff(ent["rotation"], item["rotation"])
        if da > float(item.get("rotation_tolerance_deg", 0.5)):
            problems.append(f"sai goc xoay: ve {ent['rotation']:g} do, mau {item['rotation']:g} do "
                            f"(wrong rotation)")
    if item.get("length") is not None and ent.get("length") is not None:
        dl = _r(ent["length"] - float(item["length"]))
        if abs(dl) > tol:
            problems.append(f"sai chieu dai {dl:+g} mm (wrong length)")
    if item.get("closed") is not None and ent.get("closed") is not None:
        if bool(item["closed"]) != bool(ent["closed"]):
            problems.append("polyline dong/mo khong dung mau (closed flag differs)")
    return problems, detail


def _score(item: dict, ent: dict) -> float:
    exp, act = _expected_bbox(item), ent.get("bbox")
    if exp is None or act is None:
        return 0.0 if item.get("handle") else 1e9
    return sum(abs(act[k] - exp[k]) for k in range(4))


def _gap(a: list[float], b: list[float], axis: str) -> float:
    i0, i1 = (0, 2) if axis == "x" else (1, 3)
    return max(b[i0] - a[i1], a[i0] - b[i1])


def verify(spec: dict, entities: list[dict]) -> dict:
    """Compare a reference table with the entities read back from the drawing."""
    tol = float(spec.get("tolerance_mm", 1.0))
    items = list(spec.get("items") or [])
    ignore = {normalize_type(t) for t in spec.get("ignore_types", DEFAULT_IGNORE_TYPES)}
    layers = set(spec.get("layers") or [])
    if not layers:
        layers = {i["layer"] for i in items if i.get("layer")}

    # Greedy match: best (lowest score) pair first, each entity used once.
    pairs = []
    for ii, item in enumerate(items):
        for ei, ent in enumerate(entities):
            if _candidate_ok(item, ent):
                pairs.append((_score(item, ent), ii, ei))
    pairs.sort()
    match: dict[int, int] = {}
    used: set[int] = set()
    for _, ii, ei in pairs:
        if ii in match or ei in used:
            continue
        match[ii] = ei
        used.add(ei)

    results = []
    for ii, item in enumerate(items):
        name = item.get("name") or f"item {ii + 1}"
        if ii not in match:
            results.append({"name": name, "status": "thieu",
                            "problems": ["khong tim thay trong ban ve (missing)"],
                            "expected_bbox": _expected_bbox(item)})
            continue
        problems, detail = _compare(item, entities[match[ii]], tol)
        results.append({"name": name, "status": "lech" if problems else "khop",
                        "problems": problems, "expected_bbox": _expected_bbox(item), **detail})

    extras = []
    for ei, ent in enumerate(entities):
        if ei in used or ent.get("type") in ignore:
            continue
        if layers and ent.get("layer") not in layers:
            continue
        extras.append({k: ent.get(k) for k in ("handle", "type", "layer", "block", "bbox", "text")
                       if ent.get(k) is not None})

    by_name = {r["name"]: r for r in results}
    gap_results = []
    for g in spec.get("gaps") or []:
        ra, rb = by_name.get(g.get("a")), by_name.get(g.get("b"))
        gname = g.get("name") or f"{g.get('a')} - {g.get('b')}"
        if not ra or not rb or not ra.get("actual_bbox") or not rb.get("actual_bbox"):
            gap_results.append({"name": gname, "status": "thieu",
                                "problems": ["thieu doi tuong de do khoang ho (missing item)"]})
            continue
        axis = str(g.get("axis", "x")).lower()
        val = _r(_gap(ra["actual_bbox"], rb["actual_bbox"], axis))
        probs = []
        if g.get("expected_mm") is not None and abs(val - float(g["expected_mm"])) > tol:
            probs.append(f"khoang ho {val:g} mm, mau {float(g['expected_mm']):g} mm")
        if g.get("min_mm") is not None and val < float(g["min_mm"]) - tol:
            probs.append(f"khoang ho {val:g} mm < toi thieu {float(g['min_mm']):g} mm")
        gap_results.append({"name": gname, "axis": axis, "actual_mm": val,
                            "status": "lech" if probs else "khop", "problems": probs})

    n_bad = sum(r["status"] != "khop" for r in results) + sum(g["status"] != "khop" for g in gap_results)
    extra_bad = 0 if spec.get("allow_extra") else len(extras)
    ok = n_bad == 0 and extra_bad == 0
    counts = {s: sum(r["status"] == s for r in results) for s in ("khop", "lech", "thieu")}
    summary_vi = (f"{'KHOP' if ok else 'CHUA KHOP'}: {counts['khop']}/{len(items)} doi tuong khop, "
                  f"{counts['lech']} lech, {counts['thieu']} thieu, {len(extras)} thua"
                  + (f", {sum(g['status'] != 'khop' for g in gap_results)} khoang ho sai"
                     if gap_results else ""))
    return {"ok": ok, "summary_vi": summary_vi, "tolerance_mm": tol, "counts": counts,
            "items": results, "gaps": gap_results, "extras": extras,
            "checked_layers": sorted(layers) if layers else "all"}


def load_spec(data: dict) -> dict:
    """Spec inline (data.spec) or from a JSON file (data.spec_path)."""
    if data.get("spec_path"):
        return json.loads(Path(data["spec_path"]).read_text(encoding="utf-8"))
    spec = data.get("spec")
    if not isinstance(spec, dict):
        raise ValueError("verify needs data.spec (dict) or data.spec_path (JSON file); "
                         "see operation 'template'")
    return spec
