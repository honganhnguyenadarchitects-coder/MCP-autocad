"""Ke hoach ve — check a drawing plan before anything is drawn, then draw it in one go.

Ideas taken (no code copied) from public MCP CAD projects:
  * best-cad-mcp (MIT): validate / dry-run a multi-step plan, then execute with rollback.
  * AEC Pilot (commercial, page only): refuse unknown catalogue names and suggest close ones.
  * Autodesk AutoCAD MCP (docs only): "check against a template" before trusting a drawing.

Flow for Claude Code:
  1. ``mau``      — get the plan template.
  2. ``kiem_tra`` — read-only. Checks every step (numbers, units, block names in the drawing,
                    scale 1, no labels, layer not 0), computes each step's bounding box from
                    the module size, then checks clashes and required gaps (e.g. aisle >= 900).
                    Nothing is drawn.
  3. ``chay``     — runs ``kiem_tra`` again; draws only when there is no error. Steps run in
                    the order given (never reordered). If a step fails, everything drawn by
                    this run is erased again (rollback). Returns the handles and a spec for
                    ``doi_chieu verify`` (PR #7) so the result can be read back and compared.

All lengths in drawing units (mm), angles in degrees. Pure Python except ``run_plan``.
"""

from __future__ import annotations

import copy
import difflib
import math
from typing import Any

DRAW_OPS = ("insert", "rectangle", "line", "polyline", "circle")
LABEL_OPS = ("text", "mtext", "label", "leader")

TEMPLATE: dict[str, Any] = {
    "units": "mm",
    "no_labels": True,
    "allow_overlap": False,
    "allow_scale": False,
    "layer": "A-FLOR-CSWK",
    "modules": {
        "POS-2170": {"w": 2170, "h": 650},
        "BACK-2170": {"w": 2170, "h": 600},
    },
    "steps": [
        {"name": "Quay truoc (POS)", "op": "insert", "block": "POS-2170", "x": 0, "y": 0,
         "rotation": 0},
        {"name": "Quay sau", "op": "insert", "block": "BACK-2170", "x": 0, "y": 1550,
         "rotation": 0},
    ],
    "gaps": [
        {"name": "Loi di giua quay truoc va quay sau", "a": "Quay truoc (POS)",
         "b": "Quay sau", "axis": "y", "min_mm": 900},
    ],
}

_HELP = (
    "modules: kich thuoc module thu vien {ten_block: {w, h} hoac {bbox: [x0,y0,x1,y1]}} tinh tu "
    "diem chen (mac dinh diem chen = goc duoi-trai). Thieu thi backend ezdxf tu do tu block. "
    "steps chay dung thu tu da ghi. op: insert {block,x,y,rotation?,scale?}, rectangle "
    "{x1,y1,x2,y2}, line {x1,y1,x2,y2}, polyline {points,closed?}, circle {cx,cy,r}. "
    "layer cua tung buoc hoac layer chung cua ke hoach."
)


# ---------------------------------------------------------------- helpers


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _r(v: float) -> float:
    return round(float(v), 3)


def _local_bbox(module: dict) -> list[float] | None:
    if not isinstance(module, dict):
        return None
    if "bbox" in module:
        vals = [_num(v) for v in module["bbox"]]
        if len(vals) == 4 and None not in vals:
            x0, y0, x1, y1 = vals
            return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
        return None
    w, h = _num(module.get("w")), _num(module.get("h"))
    if w is None or h is None or w <= 0 or h <= 0:
        return None
    return [0.0, 0.0, w, h]


def placed_bbox(local: list[float], x: float, y: float, rotation: float = 0.0,
                scale: float = 1.0) -> list[float]:
    """Axis-aligned bbox of a block whose local bbox is ``local``, inserted at x,y."""
    a = math.radians(rotation)
    c, s = math.cos(a), math.sin(a)
    xs, ys = [], []
    for px, py in ((local[0], local[1]), (local[2], local[1]),
                   (local[2], local[3]), (local[0], local[3])):
        px, py = px * scale, py * scale
        xs.append(x + px * c - py * s)
        ys.append(y + px * s + py * c)
    return [_r(min(xs)), _r(min(ys)), _r(max(xs)), _r(max(ys))]


def _gap(a: list[float], b: list[float], axis: str) -> float:
    i0, i1 = (0, 2) if axis == "x" else (1, 3)
    return max(b[i0] - a[i1], a[i0] - b[i1])


def _overlap_area(a: list[float], b: list[float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def _not_whole_mm(*vals: float) -> bool:
    return any(abs(v - round(v)) > 1e-6 for v in vals)


def _layer_names(payload: Any) -> set[str] | None:
    items = payload.get("layers") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return None
    out = set()
    for it in items:
        name = it.get("name") if isinstance(it, dict) else it
        if name:
            out.add(str(name))
    return out


def _block_names(payload: Any) -> set[str] | None:
    items = payload.get("blocks") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return None
    return {str(it.get("name") if isinstance(it, dict) else it) for it in items}


def measure_blocks(doc, names: list[str]) -> dict[str, dict]:
    """Local bbox of block definitions in an ezdxf document, relative to the base point."""
    from ezdxf import bbox

    out: dict[str, dict] = {}
    for name in names:
        if name not in doc.blocks:
            continue
        blk = doc.blocks[name]
        ext = bbox.extents(blk)
        if not ext.has_data:
            continue
        bx, by = blk.block.dxf.base_point[0], blk.block.dxf.base_point[1]
        out[name] = {"bbox": [_r(ext.extmin.x - bx), _r(ext.extmin.y - by),
                              _r(ext.extmax.x - bx), _r(ext.extmax.y - by)],
                     "measured": True}
    return out


# ---------------------------------------------------------------- check


def check_plan(plan: dict, blocks: set[str] | None = None, layers: set[str] | None = None,
               measured: dict[str, dict] | None = None) -> dict:
    """Check a plan without drawing. ``blocks``/``layers`` = names in the drawing (None = unknown)."""
    loi: list[dict] = []
    canh_bao: list[dict] = []
    buoc: list[dict] = []

    def err(step: str, msg: str) -> None:
        loi.append({"buoc": step, "loi": msg})

    def warn(step: str, msg: str) -> None:
        canh_bao.append({"buoc": step, "canh_bao": msg})

    if not isinstance(plan, dict):
        return _result([{"buoc": "-", "loi": "ke hoach phai la object JSON"}], [], [], {})
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        err("-", "thieu steps (danh sach buoc ve)")
        return _result(loi, canh_bao, buoc, {})

    units = str(plan.get("units", "mm")).lower()
    if units != "mm":
        err("-", f"don vi phai la mm, ke hoach ghi '{units}'")
    no_labels = bool(plan.get("no_labels", True))
    allow_scale = bool(plan.get("allow_scale", False))
    default_layer = plan.get("layer")
    modules = dict(measured or {})
    for k, v in (plan.get("modules") or {}).items():
        modules[str(k)] = v  # sizes written by the user win over measured ones
    block_upper = {b.upper(): b for b in blocks} if blocks is not None else None

    seen: set[str] = set()
    for i, st in enumerate(steps, start=1):
        if not isinstance(st, dict):
            err(f"#{i}", "buoc phai la object")
            continue
        name = str(st.get("name") or f"#{i}")
        if not st.get("name"):
            warn(name, "buoc chua co ten; dat ten de doi chieu va ghi khoang ho")
        if name in seen:
            err(name, "trung ten buoc")
        seen.add(name)
        op = str(st.get("op", "")).lower()
        rec: dict[str, Any] = {"name": name, "op": op, "thu_tu": i}

        if op in LABEL_OPS:
            if no_labels:
                err(name, f"'{op}' la nhan/chu: ban ve quay khong them nhan hay ma "
                          "(dat no_labels=false neu nguoi dung yeu cau)")
            else:
                err(name, f"op '{op}' chua ho tro trong ke_hoach; dung annotation sau khi ve")
            continue
        if op not in DRAW_OPS:
            err(name, f"op '{op}' khong hop le; dung mot trong {', '.join(DRAW_OPS)}")
            continue

        layer = st.get("layer", default_layer)
        if not layer:
            err(name, "thieu layer (ghi layer cho buoc hoac layer chung cua ke hoach)")
        elif str(layer) == "0":
            err(name, "khong ve len layer 0; dung layer NCS")
        elif layers is not None and str(layer) not in layers:
            warn(name, f"layer '{layer}' chua co trong ban ve; chay se tao layer nay")
        rec["layer"] = layer

        if op == "insert":
            blk = st.get("block")
            x, y = _num(st.get("x")), _num(st.get("y"))
            rot = _num(st.get("rotation", 0))
            sc = _num(st.get("scale", 1))
            if not blk:
                err(name, "thieu ten block")
                continue
            blk = str(blk)
            if None in (x, y, rot, sc):
                err(name, "x, y, rotation, scale phai la so")
                continue
            if block_upper is not None:
                if blk in blocks:
                    pass
                elif blk.upper() in block_upper:
                    err(name, f"block '{blk}' sai chu hoa/thuong; trong ban ve la "
                              f"'{block_upper[blk.upper()]}'")
                else:
                    near = difflib.get_close_matches(blk, sorted(blocks), n=3, cutoff=0.6)
                    hint = f"; gan giong: {', '.join(near)}" if near else ""
                    err(name, f"block '{blk}' khong co trong ban ve{hint}")
            if sc != 1 and not allow_scale:
                err(name, f"scale {sc:g}: module thu vien phai scale 1 "
                          "(dat allow_scale=true neu nguoi dung yeu cau)")
            if sc <= 0:
                err(name, "scale phai > 0")
            if rot != 0 and abs(rot) <= 2 * math.pi + 1e-9 and rot != round(rot):
                warn(name, f"rotation {rot:g} trong giong radian; tool dung DO")
            if _not_whole_mm(x, y):
                warn(name, f"toa do le mm ({x:g}, {y:g}); kiem lai so lay tu hinh")
            local = _local_bbox(modules.get(blk))
            rec.update({"block": blk, "x": x, "y": y, "rotation": rot, "scale": sc})
            if local is None:
                warn(name, f"chua biet kich thuoc module '{blk}' (them vao modules); "
                           "bo qua kiem tra chong lan / khoang ho cho buoc nay")
            else:
                rec["bbox"] = placed_bbox(local, x, y, rot, sc)
        elif op in ("rectangle", "line"):
            vals = [_num(st.get(k)) for k in ("x1", "y1", "x2", "y2")]
            if None in vals:
                err(name, f"{op} can x1, y1, x2, y2 (2 diem goc, khong phai rong/sau)")
                continue
            x1, y1, x2, y2 = vals
            if op == "rectangle" and (x1 == x2 or y1 == y2):
                err(name, "hinh chu nhat rong hoac sau bang 0")
            if op == "line" and x1 == x2 and y1 == y2:
                err(name, "doan thang dai bang 0")
            if _not_whole_mm(*vals):
                warn(name, "toa do le mm; kiem lai so lay tu hinh")
            rec.update({"x1": x1, "y1": y1, "x2": x2, "y2": y2,
                        "bbox": [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]})
            if op == "line":
                rec["length"] = _r(math.hypot(x2 - x1, y2 - y1))
        elif op == "polyline":
            pts = st.get("points")
            ok = isinstance(pts, list) and len(pts) >= 2 and all(
                isinstance(p, (list, tuple)) and len(p) >= 2
                and _num(p[0]) is not None and _num(p[1]) is not None for p in pts)
            if not ok:
                err(name, "polyline can points: danh sach >= 2 diem [x, y] tuyet doi")
                continue
            pts = [[_num(p[0]), _num(p[1])] for p in pts]
            if _not_whole_mm(*(v for p in pts for v in p)):
                warn(name, "toa do le mm; kiem lai so lay tu hinh")
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            rec.update({"points": pts, "closed": bool(st.get("closed", False)),
                        "bbox": [min(xs), min(ys), max(xs), max(ys)]})
        elif op == "circle":
            cx, cy, r = (_num(st.get(k)) for k in ("cx", "cy", "r"))
            if None in (cx, cy, r) or r <= 0:
                err(name, "circle can cx, cy va r > 0")
                continue
            rec.update({"cx": cx, "cy": cy, "r": r, "bbox": [cx - r, cy - r, cx + r, cy + r]})
        buoc.append(rec)

    # clashes between placed modules / shapes (lines have no area)
    if not plan.get("allow_overlap", False):
        boxed = [b for b in buoc if "bbox" in b and b["op"] != "line"]
        for ia in range(len(boxed)):
            for ib in range(ia + 1, len(boxed)):
                a, b = boxed[ia], boxed[ib]
                area = _overlap_area(a["bbox"], b["bbox"])
                if area > 1.0:  # > 1 mm2: real overlap, touching edges is fine
                    err(b["name"], f"chong len '{a['name']}' ({area:g} mm2)")

    by_name = {b["name"]: b for b in buoc}
    for g in plan.get("gaps") or []:
        gname = str(g.get("name") or f"{g.get('a')} - {g.get('b')}")
        a, b = by_name.get(g.get("a")), by_name.get(g.get("b"))
        axis = str(g.get("axis", "y")).lower()
        mn = _num(g.get("min_mm"))
        mx = _num(g.get("max_mm"))
        if a is None or b is None:
            err(gname, "khoang ho tham chieu ten buoc khong co (a/b)")
            continue
        if axis not in ("x", "y"):
            err(gname, "axis phai la x hoac y")
            continue
        if "bbox" not in a or "bbox" not in b:
            warn(gname, "chua tinh duoc khoang ho vi thieu kich thuoc module")
            continue
        val = _r(_gap(a["bbox"], b["bbox"], axis))
        if mn is not None and val < mn:
            err(gname, f"khoang ho {val:g} mm < toi thieu {mn:g} mm")
        if mx is not None and val > mx:
            err(gname, f"khoang ho {val:g} mm > toi da {mx:g} mm")

    return _result(loi, canh_bao, buoc, _spec(plan, buoc))


def _spec(plan: dict, buoc: list[dict]) -> dict:
    """Spec in the format of doi_chieu (PR #7) so the drawing can be verified after chay."""
    type_of = {"insert": "INSERT", "rectangle": "LWPOLYLINE", "polyline": "LWPOLYLINE",
               "line": "LINE", "circle": "CIRCLE"}
    items = []
    for b in buoc:
        it: dict[str, Any] = {"name": b["name"], "type": type_of[b["op"]]}
        if b.get("layer"):
            it["layer"] = b["layer"]
        if b["op"] == "insert":
            it["block"] = b["block"]
            it["rotation"] = b["rotation"]
        if "bbox" in b:
            it["bbox"] = b["bbox"]
        if "length" in b:
            it["length"] = b["length"]
        if b["op"] == "rectangle":
            it["closed"] = True
        elif b["op"] == "polyline":
            it["closed"] = b["closed"]
        if b.get("handle"):
            it["handle"] = b["handle"]
        items.append(it)
    layers = sorted({str(b["layer"]) for b in buoc if b.get("layer")})
    return {"tolerance_mm": plan.get("tolerance_mm", 1) if isinstance(plan, dict) else 1,
            "layers": layers, "allow_extra": False, "items": items,
            "gaps": copy.deepcopy(plan.get("gaps") or []) if isinstance(plan, dict) else []}


def _result(loi, canh_bao, buoc, spec) -> dict:
    ok = not loi
    if ok:
        s = f"Ke hoach hop le: {len(buoc)} buoc"
        if canh_bao:
            s += f", {len(canh_bao)} canh bao can xem"
        s += ". Chua ve gi."
    else:
        s = f"Ke hoach co {len(loi)} loi, chua ve gi. Sua loi roi kiem tra lai."
    return {"ok": ok, "summary_vi": s, "loi": loi, "canh_bao": canh_bao, "buoc": buoc,
            "doi_chieu_spec": spec}


# ---------------------------------------------------------------- run


async def _names(backend) -> tuple[set[str] | None, set[str] | None, dict[str, dict]]:
    blocks = layers = None
    measured: dict[str, dict] = {}
    try:
        r = await backend.block_list()
        if r.ok:
            blocks = _block_names(r.payload)
    except Exception:
        pass
    try:
        r = await backend.layer_list()
        if r.ok:
            layers = _layer_names(r.payload)
    except Exception:
        pass
    doc = getattr(backend, "_doc", None)
    if getattr(backend, "name", "") == "ezdxf" and doc is not None and blocks:
        try:
            measured = measure_blocks(doc, sorted(blocks))
        except Exception:
            measured = {}
    return blocks, layers, measured


async def check_with_backend(backend, plan: dict) -> dict:
    blocks, layers, measured = await _names(backend)
    out = check_plan(plan, blocks, layers, measured)
    if blocks is None:
        out["canh_bao"].append({"buoc": "-", "canh_bao": "khong doc duoc danh sach block; "
                                "chua kiem ten block"})
    return out


def _undo_mark(backend, start: bool) -> bool:
    if getattr(backend, "name", "") != "com":
        return False
    try:
        doc = backend._doc
        backend._call(doc.StartUndoMark if start else doc.EndUndoMark)
        return True
    except Exception:
        return False


async def _current_layer(backend) -> str | None:
    for var in ("CLAYER", "$CLAYER"):
        try:
            r = await backend.drawing_get_variables([var])
        except Exception:
            continue
        if r.ok and isinstance(r.payload, dict):
            v = r.payload.get(var)
            if v:
                return str(v)
    return None


async def _draw(backend, b: dict):
    op = b["op"]
    layer = b.get("layer")
    if op == "insert":
        if layer:
            r = await backend.layer_set_current(layer)
            if not r.ok:
                return r
        return await backend.block_insert(b["block"], b["x"], b["y"], b["scale"], b["rotation"])
    if op == "rectangle":
        return await backend.create_rectangle(b["x1"], b["y1"], b["x2"], b["y2"], layer=layer)
    if op == "line":
        return await backend.create_line(b["x1"], b["y1"], b["x2"], b["y2"], layer=layer)
    if op == "polyline":
        return await backend.create_polyline(b["points"], closed=b["closed"], layer=layer)
    return await backend.create_circle(b["cx"], b["cy"], b["r"], layer=layer)


async def run_plan(backend, plan: dict, rollback: bool = True) -> dict:
    """Check, then draw every step in the given order. Erase this run's work if a step fails."""
    out = await check_with_backend(backend, plan)
    if not out["ok"]:
        out["da_ve"] = []
        return out

    buoc = out["buoc"]
    old_layer = await _current_layer(backend)
    existing = (await _names(backend))[1]
    created_layers = []
    for lay in sorted({str(b["layer"]) for b in buoc if b.get("layer")}):
        if existing is not None and lay not in existing:
            r = await backend.layer_create(lay)
            if not r.ok:
                out.update(ok=False, summary_vi=f"Khong tao duoc layer '{lay}': {r.error}. "
                                                "Chua ve gi.", da_ve=[])
                return out
            created_layers.append(lay)

    grouped = _undo_mark(backend, True)
    drawn: list[dict] = []
    failed = None
    try:
        for b in buoc:
            try:
                r = await _draw(backend, b)
            except Exception as e:  # noqa: BLE001 - report any backend failure per step
                failed = (b["name"], str(e))
                break
            handle = (r.payload or {}).get("handle") if r.ok and isinstance(r.payload, dict) else None
            if not r.ok or not handle:
                failed = (b["name"], r.error or "backend khong tra handle")
                break
            b["handle"] = handle
            drawn.append({"name": b["name"], "handle": handle})
    finally:
        if grouped:
            _undo_mark(backend, False)
        if old_layer:
            try:
                await backend.layer_set_current(old_layer)
            except Exception:
                pass

    if failed:
        erased = []
        if rollback:
            for d in reversed(drawn):
                try:
                    r = await backend.entity_erase(d["handle"])
                    if r.ok:
                        erased.append(d["handle"])
                except Exception:
                    pass
        out["ok"] = False
        out["loi"].append({"buoc": failed[0], "loi": f"ve that bai: {failed[1]}"})
        out["da_ve"] = [] if rollback and len(erased) == len(drawn) else drawn
        left = len(drawn) - len(erased)
        out["summary_vi"] = (
            f"Dung o buoc '{failed[0]}'. "
            + (f"Da xoa lai {len(erased)} doi tuong vua ve." if rollback else "Khong hoan tac.")
            + (f" Con {left} doi tuong chua xoa duoc, kiem tra tay." if rollback and left else "")
        )
        for b in buoc:
            b.pop("handle", None)
        out["doi_chieu_spec"] = _spec(plan, buoc)
        return out

    out["da_ve"] = drawn
    out["layer_moi"] = created_layers
    out["doi_chieu_spec"] = _spec(plan, buoc)
    out["summary_vi"] = (f"Da ve {len(drawn)} buoc theo dung thu tu. Chay doi_chieu verify "
                         "voi doi_chieu_spec truoc khi bao xong.")
    return out


def help_text() -> str:
    return _HELP
