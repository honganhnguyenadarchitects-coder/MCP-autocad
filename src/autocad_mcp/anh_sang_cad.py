"""Anh sang CAD / Image to CAD: turn a photo, scan or PDF of a plan into a CAD drawing.

Token-saving workflow (the client model is the reader; no second AI is called):

1. ``load_image``  returns a SMALL image (default 1024 px long side) with a coordinate grid
   labelled in ORIGINAL pixels. The model reads approximate points from it.
2. ``load_image`` with ``crop`` zooms only where text or dimensions are too small, instead of
   sending the whole page at high resolution.
3. ``trace`` takes rough points (px) plus the WRITTEN dimensions. Written dimensions are the
   authority: vertices snap to the dimension stations, near-orthogonal segments are
   straightened, close endpoints are merged. So points only need to be roughly right and the
   model does not have to measure precisely or re-zoom many times. ``trace`` returns a short
   text report and a ``trace_id``; the data is kept server-side.
4. ``draw`` takes only the ``trace_id`` (nothing is sent again), draws in AutoCAD (COM,
   AutoCAD LT) or a DXF, and inserts the image as a scaled underlay on a non-plotting layer.

Units: millimeters. Image y runs down; CAD y runs up (handled by the calibration).
"""

from __future__ import annotations

import base64
import io
import math
import uuid
from pathlib import Path
from typing import Any

from autocad_mcp import architecture as arch
from autocad_mcp import tu_ve_cad_trien_khai as tk

Point = tuple[float, float]

LAYER_DOOR = "A-DOOR"  # NCS v5: Doors
LAYER_GLAZ = "A-GLAZ"  # NCS v5: Glazing
LAYER_UNDERLAY = tk.LAYER_NPLT  # the reference image never plots

LINE_LAYERS = {
    "wall": tk.LAYER_WALL,
    "casework": tk.LAYER_CASEWORK,
    "equipment": tk.LAYER_EQUIPMENT,
    "grid": tk.LAYER_GRID,
    "note": tk.LAYER_NOTE,
    "text": tk.LAYER_TEXT,
}

EXTRA_LAYERS = {
    LAYER_DOOR: {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Doors / Cua di"},
    LAYER_GLAZ: {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Glazing / Cua so, kinh"},
}

DEFAULT_MAX_SIDE = 1024  # ~1,000-1,400 image tokens; enough to read a plan's shape
MAX_TRACES = 20
_TRACES: dict[str, dict[str, Any]] = {}

# ---------------------------------------------------------------------------
# 1. Image loading / Doc anh (nho gon, co luoi toa do)
# ---------------------------------------------------------------------------


def open_image(path: str, page: int = 1, dpi: int = 150):
    """Open a PNG/JPG/TIF/BMP/WebP or one page of a PDF as an upright RGB Pillow image."""
    from PIL import Image, ImageOps

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Khong tim thay file / File not found: {path}")
    if p.suffix.lower() == ".pdf":
        import pymupdf

        with pymupdf.open(p) as doc:
            if not 1 <= page <= len(doc):
                raise ValueError(f"PDF co {len(doc)} trang / PDF has {len(doc)} pages")
            pix = doc[page - 1].get_pixmap(dpi=dpi)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            img.load()
    else:
        img = Image.open(p)
        img = ImageOps.exif_transpose(img)  # phone photos come rotated
    return img.convert("RGB")


def _nice_step(span: float, target_lines: int = 10) -> int:
    raw = span / max(target_lines, 1)
    mag = 10 ** math.floor(math.log10(max(raw, 1)))
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return int(m * mag)
    return int(10 * mag)


def render_view(img, crop: list[float] | None = None, max_side: int = DEFAULT_MAX_SIDE,
                grid: bool = True, grid_step: int | None = None, enhance: bool = True,
                fmt: str = "JPEG") -> tuple[bytes, dict[str, Any]]:
    """A small view of the image (or a crop) with a grid labelled in ORIGINAL pixels."""
    from PIL import ImageDraw, ImageOps

    W, H = img.size
    x0, y0, x1, y1 = (0, 0, W, H) if not crop else [int(round(v)) for v in crop]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x1), min(H, y1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        raise ValueError("Vung cat qua nho / Crop too small")
    view = img.crop((x0, y0, x1, y1))
    if enhance:
        view = ImageOps.autocontrast(view.convert("L"), cutoff=1).convert("RGB")
    k = min(1.0, max_side / max(view.size))
    if k < 1.0:
        view = view.resize((max(1, round(view.width * k)), max(1, round(view.height * k))))
    meta: dict[str, Any] = {"image_px": [W, H], "view_origin_px": [x0, y0], "view_scale": round(k, 5),
                            "view_px": list(view.size)}
    if grid:
        step = grid_step or _nice_step(max(x1 - x0, y1 - y0))
        draw = ImageDraw.Draw(view)
        color = (0, 140, 255)
        gx = math.ceil(x0 / step) * step
        while gx < x1:
            vx = (gx - x0) * k
            draw.line([(vx, 0), (vx, view.height)], fill=color, width=1)
            draw.text((vx + 2, 2), str(gx), fill=color)
            gx += step
        gy = math.ceil(y0 / step) * step
        while gy < y1:
            vy = (gy - y0) * k
            draw.line([(0, vy), (view.width, vy)], fill=color, width=1)
            draw.text((2, vy + 2), str(gy), fill=color)
            gy += step
        meta["grid_step_px"] = step
    buf = io.BytesIO()
    view.save(buf, format=fmt, quality=80) if fmt == "JPEG" else view.save(buf, format=fmt)
    return buf.getvalue(), meta


# ---------------------------------------------------------------------------
# 2. Calibration / Hieu chinh ty le, phoi canh
# ---------------------------------------------------------------------------


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[piv][c]) < 1e-12:
            raise ValueError("Bon diem goc khong hop le (thang hang?) / Degenerate corner points")
        m[c], m[piv] = m[piv], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    return [m[i][n] / m[i][i] for i in range(n)]


def homography(src: list[Point], dst: list[Point]) -> list[list[float]]:
    """3x3 matrix mapping 4 src points onto 4 dst points."""
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b += [u, v]
    h = _solve(a, b)
    return [h[0:3], h[3:6], [h[6], h[7], 1.0]]


def _apply(h: list[list[float]], p: Point) -> Point:
    x, y = p
    w = h[2][0] * x + h[2][1] * y + h[2][2]
    return ((h[0][0] * x + h[0][1] * y + h[0][2]) / w, (h[1][0] * x + h[1][1] * y + h[1][2]) / w)


def _inv3(m: list[list[float]]) -> list[list[float]]:
    (a, b, c), (d, e, f), (g, h, i) = m
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-15:
        raise ValueError("Ma tran hieu chinh suy bien / Singular calibration")
    inv = [[e * i - f * h, c * h - b * i, b * f - c * e],
           [f * g - d * i, a * i - c * g, c * d - a * f],
           [d * h - e * g, b * g - a * h, a * e - b * d]]
    return [[v / det for v in row] for row in inv]


def calibration(cal: dict[str, Any], all_px: list[Point]) -> dict[str, Any]:
    """Build a px -> mm transform.

    One of:
      {"p1_px": [x,y], "p2_px": [x,y], "distance_mm": 3600}  - two ends of a written dimension
      {"mm_per_px": 5.0}
      {"corners_px": [[x,y] x4 in order bottom-left, bottom-right, top-right, top-left],
       "width_mm": W, "height_mm": H}                         - photo taken at an angle
    Optional "origin_px": [x,y] becomes (0,0); default: bottom-left of the traced points.
    """
    if "corners_px" in cal:
        corners = [(float(p[0]), float(p[1])) for p in cal["corners_px"]]
        if len(corners) != 4:
            raise ValueError("corners_px can 4 diem / needs 4 points")
        w, h = float(cal["width_mm"]), float(cal["height_mm"])
        m = homography(corners, [(0, 0), (w, 0), (w, h), (0, h)])
        return {"kind": "perspective", "matrix": m, "uniform": False}
    if "mm_per_px" in cal:
        s = float(cal["mm_per_px"])
    else:
        (ax, ay), (bx, by) = cal["p1_px"], cal["p2_px"]
        dist_px = math.hypot(bx - ax, by - ay)
        if dist_px < 1:
            raise ValueError("Hai diem hieu chinh trung nhau / Calibration points coincide")
        s = float(cal["distance_mm"]) / dist_px
    if s <= 0:
        raise ValueError("Ty le phai > 0 / Scale must be > 0")
    if cal.get("origin_px"):
        ox, oy = float(cal["origin_px"][0]), float(cal["origin_px"][1])
    elif all_px:
        ox, oy = min(p[0] for p in all_px), max(p[1] for p in all_px)
    else:
        ox, oy = 0.0, 0.0
    m = [[s, 0.0, -s * ox], [0.0, -s, s * oy], [0.0, 0.0, 1.0]]
    return {"kind": "scale", "matrix": m, "uniform": True, "mm_per_px": s}


# ---------------------------------------------------------------------------
# 3. Trace: px -> mm, snap to written dimensions / Do hinh, bam theo kich thuoc ghi
# ---------------------------------------------------------------------------


def _stations(chains: list[dict], axis: str, to_mm) -> list[dict]:
    out = []
    for ci, ch in enumerate(chains):
        if ch.get("axis", "x") != axis:
            continue
        start = to_mm(tuple(ch["start_px"]))
        pos = start[0] if axis == "x" else start[1]
        out.append({"value": pos, "chain": ci, "index": 0})
        for i, v in enumerate(ch["values_mm"], start=1):
            pos += float(v) if axis == "x" else float(v) * (1 if ch.get("direction", "up") == "up" else -1)
            out.append({"value": pos, "chain": ci, "index": i})
    return out


def _snap(value: float, stations: list[dict], tol: float) -> tuple[float, float | None]:
    best = None
    for s in stations:
        d = abs(s["value"] - value)
        if d <= tol and (best is None or d < best[1]):
            best = (s["value"], d)
    return (best[0], best[1]) if best else (value, None)


def trace(spec: dict[str, Any]) -> dict[str, Any]:
    """Convert traced px geometry to mm, reconciled with the written dimensions.

    spec:
      calibration: see calibration()
      walls:  [{points_px: [[x,y],...], closed?: false, thickness_mm?: 200, justify?: center,
                openings?: [{segment: 0-based, at_px: [x,y] (centre), width_mm, type: door|window|opening,
                             swing?, hinge?, double?, label?}]}]
      lines:  [{points_px, closed?: false, kind?: casework|equipment|grid|note|wall}]
      texts:  [{at_px, text, height_mm?: 200}]
      dims:   [{axis: x|y, start_px: [x,y], values_mm: [...], overall_mm?, direction?: up|down}]
              The written dimension strings. x chains run left to right; y chains bottom to top
              (direction "down" if read top to bottom).
      unreadable: ["dimension above door D2 is illegible", ...]  - becomes questions
      snap_tolerance_mm?: 250, ortho_tolerance_deg?: 5, merge_tolerance_mm?: 60,
      discrepancy_mm?: 50
    """
    walls = spec.get("walls") or []
    lines = spec.get("lines") or []
    texts = spec.get("texts") or []
    chains = spec.get("dims") or []
    all_px: list[Point] = []
    for w in walls:
        all_px += [tuple(p) for p in w["points_px"]]
    for ln in lines:
        all_px += [tuple(p) for p in ln["points_px"]]
    if not all_px:
        raise ValueError("Chua co tuong hoac net nao / No walls or lines traced")
    cal_in = dict(spec.get("calibration") or {})
    if not cal_in.get("origin_px") and "corners_px" not in cal_in:
        # Default origin: where the written dimension chains start, so marks land on round numbers.
        xc = next((c for c in chains if c.get("axis", "x") == "x"), None)
        yc = next((c for c in chains if c.get("axis") == "y" and c.get("direction", "up") == "up"), None)
        ox = xc["start_px"][0] if xc else min(p[0] for p in all_px)
        oy = yc["start_px"][1] if yc else max(p[1] for p in all_px)
        cal_in["origin_px"] = [ox, oy]
    cal = calibration(cal_in, all_px)
    m = cal["matrix"]

    def to_mm(p) -> Point:
        return _apply(m, (float(p[0]), float(p[1])))

    snap_tol = float(spec.get("snap_tolerance_mm", 250))
    ortho_tol = math.radians(float(spec.get("ortho_tolerance_deg", 5)))
    merge_tol = float(spec.get("merge_tolerance_mm", 60))
    disc_tol = float(spec.get("discrepancy_mm", 50))

    xs, ys = _stations(chains, "x", to_mm), _stations(chains, "y", to_mm)
    findings: list[dict[str, Any]] = []
    questions: list[str] = [str(q) for q in spec.get("unreadable") or []]
    snapped_any = {"x": set(), "y": set()}

    def process(points_px, closed: bool, label: str) -> list[Point]:
        pts = [to_mm(p) for p in points_px]
        fixed: list[list[bool]] = []
        out: list[list[float]] = []
        for i, (x, y) in enumerate(pts):
            nx, dx = _snap(x, xs, snap_tol)
            ny, dy = _snap(y, ys, snap_tol)
            for axis, d, v in (("x", dx, nx), ("y", dy, ny)):
                if d is not None:
                    snapped_any[axis].add(round(v, 3))
                    if d > disc_tol:
                        findings.append({"element": label, "vertex": i, "axis": axis,
                                         "moved_mm": round(d, 1),
                                         "en": f"{label} vertex {i}: sketch differs from written dimension by {d:.0f} mm ({axis}).",
                                         "vi": f"{label} dinh {i}: hinh ve lech {d:.0f} mm so voi kich thuoc ghi (phuong {axis})."})
            out.append([nx, ny])
            fixed.append([dx is not None, dy is not None])
        n = len(out)
        segs = range(n if closed else n - 1)
        for i in segs:
            j = (i + 1) % n
            ddx, ddy = out[j][0] - out[i][0], out[j][1] - out[i][1]
            if math.hypot(ddx, ddy) < 1e-6:
                continue
            ang = math.atan2(abs(ddy), abs(ddx))
            if ang < ortho_tol:  # near horizontal -> same y
                k = 1
            elif abs(ang - math.pi / 2) < ortho_tol:  # near vertical -> same x
                k = 0
            else:
                continue
            if fixed[i][k] and not fixed[j][k]:
                out[j][k] = out[i][k]
            elif fixed[j][k] and not fixed[i][k]:
                out[i][k] = out[j][k]
            elif not fixed[i][k] and not fixed[j][k]:
                out[i][k] = out[j][k] = (out[i][k] + out[j][k]) / 2
            fixed[i][k] = fixed[j][k] = True
        return [(round(p[0], 1), round(p[1], 1)) for p in out]

    traced_walls = []
    for wi, w in enumerate(walls):
        pts = process(w["points_px"], bool(w.get("closed")), f"Wall/Tuong {wi + 1}")
        traced_walls.append({**{k: v for k, v in w.items() if k not in ("points_px", "openings")},
                             "points": pts, "openings": w.get("openings") or []})
    traced_lines = []
    for li, ln in enumerate(lines):
        pts = process(ln["points_px"], bool(ln.get("closed")), f"Line/Net {li + 1}")
        traced_lines.append({"points": pts, "closed": bool(ln.get("closed")), "kind": ln.get("kind", "casework")})

    # Merge endpoints that should meet (rough sketches leave small gaps).
    verts = [(e, i) for e in traced_walls + traced_lines for i in range(len(e["points"]))]
    for a in range(len(verts)):
        ea, ia = verts[a]
        pa = ea["points"][ia]
        for b in range(a + 1, len(verts)):
            eb, ib = verts[b]
            pb = eb["points"][ib]
            if pa != pb and math.hypot(pa[0] - pb[0], pa[1] - pb[1]) <= merge_tol:
                eb["points"][ib] = pa

    # Openings: centre px -> offset along the wall segment (mm).
    for wi, w in enumerate(traced_walls):
        pts, n = w["points"], len(w["points"])
        resolved = []
        for o in w["openings"]:
            seg = int(o.get("segment", 0))
            p0, p1 = pts[seg], pts[(seg + 1) % n]
            c = to_mm(o["at_px"])
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            t = ((c[0] - p0[0]) * (p1[0] - p0[0]) + (c[1] - p0[1]) * (p1[1] - p0[1])) / max(L, 1e-9)
            width = float(o["width_mm"])
            off = min(max(t - width / 2, 0.0), max(L - width, 0.0))
            r = {k: v for k, v in o.items() if k != "at_px"}
            r.update(segment=seg, offset=round(off, 1), width=width)
            resolved.append(r)
            if "offset_mm" in o:  # a written position wins
                r["offset"] = float(o["offset_mm"])
        w["openings"] = resolved

    # Written chains: totals, and stations no traced line reached.
    chain_checks = []
    for ci, ch in enumerate(chains):
        if ch.get("overall_mm") is not None:
            label = f"Dim chain {ci + 1} ({ch.get('axis', 'x')})"
            c = tk.validate_chain(ch["overall_mm"], ch["values_mm"], spec.get("tolerance_mm", 2.0), label)
            chain_checks.append(c)
            if not c["valid"]:
                questions.append(c["warning_vi"] + " / " + c["warning_en"])
        for st in (xs if ch.get("axis", "x") == "x" else ys):
            if st["chain"] == ci and round(st["value"], 3) not in snapped_any[ch.get("axis", "x")]:
                findings.append({"element": f"Dim chain {ci + 1}", "station": st["index"],
                                 "en": f"Dimension chain {ci + 1}, mark {st['index']}: no traced line there.",
                                 "vi": f"Chuoi kich thuoc {ci + 1}, moc {st['index']}: khong co net nao tai do."})

    if not chains:
        questions.append("Khong co kich thuoc ghi nao: hinh chi theo ty le uoc luong, can xac nhan. / "
                         "No written dimensions: geometry is only as accurate as the scale.")

    traced_texts = [{"at": [round(v, 1) for v in to_mm(t["at_px"])], "text": str(t["text"]),
                     "height": float(t.get("height_mm", 200))} for t in texts]
    traced_dims = []
    for ch in chains:
        axis = ch.get("axis", "x")
        start = to_mm(ch["start_px"])
        pos = start[0] if axis == "x" else start[1]
        sign = 1 if axis == "x" or ch.get("direction", "up") == "up" else -1
        marks = [pos]
        for v in ch["values_mm"]:
            pos += sign * float(v)
            marks.append(pos)
        traced_dims.append({"axis": axis, "marks": marks, "at": start[1] if axis == "x" else start[0]})

    result = {
        "calibration": cal,
        "walls": traced_walls,
        "lines": traced_lines,
        "texts": traced_texts,
        "dims": traced_dims,
        "findings": findings,
        "chain_checks": chain_checks,
        "questions": questions,
    }
    return result


def store(result: dict[str, Any], image_path: str | None, page: int) -> str:
    trace_id = uuid.uuid4().hex[:8]
    if len(_TRACES) >= MAX_TRACES:
        _TRACES.pop(next(iter(_TRACES)))
    _TRACES[trace_id] = {**result, "image_path": image_path, "page": page}
    return trace_id


def get_trace(trace_id: str) -> dict[str, Any]:
    if trace_id not in _TRACES:
        raise KeyError("trace_id khong ton tai (server da khoi dong lai?) / unknown trace_id: run trace again")
    return _TRACES[trace_id]


def summary(result: dict[str, Any], trace_id: str) -> dict[str, Any]:
    """Compact report: counts, sizes, problems. No coordinate dumps (saves tokens)."""
    xs = [p[0] for e in result["walls"] + result["lines"] for p in e["points"]]
    ys = [p[1] for e in result["walls"] + result["lines"] for p in e["points"]]
    cal = result["calibration"]
    return {
        "trace_id": trace_id,
        "calibration": cal["kind"] + (f", {cal['mm_per_px']:.3f} mm/px" if cal.get("mm_per_px") else ""),
        "extent_mm": [round(max(xs) - min(xs)), round(max(ys) - min(ys))],
        "walls": len(result["walls"]),
        "openings": sum(len(w["openings"]) for w in result["walls"]),
        "lines": len(result["lines"]),
        "texts": len(result["texts"]),
        "dim_chains": len(result["dims"]),
        "findings": [f["vi"] for f in result["findings"]][:15],
        "more_findings": max(0, len(result["findings"]) - 15),
        "questions": result["questions"],
        "next": "Hoi nguoi dung cac 'questions' truoc khi ve; roi goi draw voi trace_id. / "
                "Ask the user the questions before drawing, then call draw with trace_id.",
    }


# ---------------------------------------------------------------------------
# 4. Preview overlay / Anh doi chieu
# ---------------------------------------------------------------------------


def preview(result: dict[str, Any], img, max_side: int = 900) -> bytes:
    """Traced geometry (red) and written dimension marks (blue) drawn back over the image."""
    from PIL import ImageDraw

    inv = _inv3(result["calibration"]["matrix"])
    view = img.convert("L").convert("RGB")
    draw = ImageDraw.Draw(view)
    lw = max(2, round(max(view.size) / 500))

    def px(p):
        return _apply(inv, (p[0], p[1]))

    for e in result["walls"] + result["lines"]:
        pts = [px(p) for p in e["points"]]
        if e.get("closed"):
            pts.append(pts[0])
        draw.line(pts, fill=(230, 30, 30), width=lw)
    for d in result["dims"]:
        for mk in d["marks"]:
            a, b = ((mk, d["at"] - 150), (mk, d["at"] + 150)) if d["axis"] == "x" else \
                ((d["at"] - 150, mk), (d["at"] + 150, mk))
            draw.line([px(a), px(b)], fill=(20, 90, 230), width=lw)
    k = min(1.0, max_side / max(view.size))
    if k < 1.0:
        view = view.resize((round(view.width * k), round(view.height * k)))
    buf = io.BytesIO()
    view.save(buf, format="JPEG", quality=75)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 5. Primitives and drawing / Ve
# ---------------------------------------------------------------------------


def primitives(result: dict[str, Any], dim_offset_mm: float = 600) -> list[dict]:
    prims: list[dict] = []
    for w in result["walls"]:
        base = dict(points=w["points"], thickness=float(w.get("thickness_mm", 200)),
                    closed=bool(w.get("closed")), justify=w.get("justify", "center"))
        ops = w["openings"]
        outline = arch.wall_primitives(**base, openings=ops, layer=tk.LAYER_WALL, opening_layer="__OPEN__")
        prims += [p for p in outline if p["layer"] not in ("__OPEN__", arch.LAYER_TEXT)]
        for layer, kinds in ((LAYER_DOOR, ("door", "cuadi", "cua_di", "opening")),
                             (LAYER_GLAZ, ("window", "cuaso", "cua_so"))):
            subset = [o for o in ops if str(o.get("type", "door")).lower() in kinds]
            if subset:
                for p in arch.wall_primitives(**base, openings=subset, layer="__WALL__", opening_layer=layer):
                    if p["layer"] == layer:
                        prims.append(p)
                    elif p["layer"] == arch.LAYER_TEXT:
                        prims.append({**p, "layer": tk.LAYER_TEXT})
    for ln in result["lines"]:
        prims.append({"kind": "polyline", "points": [list(p) for p in ln["points"]],
                      "closed": ln["closed"], "layer": LINE_LAYERS.get(ln["kind"], tk.LAYER_CASEWORK)})
    for t in result["texts"]:
        prims.append({"kind": "text", "insert": t["at"], "text": t["text"], "height": t["height"],
                      "rotation": 0.0, "layer": tk.LAYER_TEXT})
    for d in result["dims"]:
        marks = d["marks"]
        for a, b in zip(marks, marks[1:]):
            if d["axis"] == "x":
                p1, p2, dp = (a, d["at"]), (b, d["at"]), ((a + b) / 2, d["at"])
            else:
                p1, p2, dp = (d["at"], a), (d["at"], b), (d["at"], (a + b) / 2)
            prims.append({"kind": "dim", "p1": list(p1), "p2": list(p2), "dim_point": list(dp),
                          "layer": tk.LAYER_DIMS})
    return prims


def underlay_image(result: dict[str, Any], img, out_dir: str, max_side: int = 3000) -> dict[str, Any]:
    """Save the image aligned to the drawing (rectified if perspective) and return its placement."""
    from PIL import Image

    m = result["calibration"]["matrix"]
    W, H = img.size
    corners = [_apply(m, p) for p in ((0, 0), (W, 0), (W, H), (0, H))]
    xmin, xmax = min(c[0] for c in corners), max(c[0] for c in corners)
    ymin, ymax = min(c[1] for c in corners), max(c[1] for c in corners)
    if result["calibration"]["uniform"]:
        out = img
        k = (xmax - xmin) / W  # mm per output px
    else:
        k = max(xmax - xmin, ymax - ymin) / max_side
        ow, oh = max(1, round((xmax - xmin) / k)), max(1, round((ymax - ymin) / k))
        a = [[k, 0.0, xmin], [0.0, -k, ymax], [0.0, 0.0, 1.0]]  # output px -> mm
        inv = _inv3(m)
        comp = [[sum(inv[r][t] * a[t][c] for t in range(3)) for c in range(3)] for r in range(3)]
        coeffs = [v / comp[2][2] for row in comp for v in row][:8]
        out = img.transform((ow, oh), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BICUBIC,
                            fillcolor=(255, 255, 255))
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    path = str(Path(out_dir) / f"underlay_{uuid.uuid4().hex[:6]}.png")
    out.save(path)
    return {"path": path, "insert": [xmin, ymin], "width_mm": out.width * k, "height_mm": out.height * k,
            "pixels": [out.width, out.height]}


async def setup(backend) -> None:
    await tk.setup(backend)
    await arch.setup_layers(backend, EXTRA_LAYERS)


async def draw(backend, trace_id: str, output_dxf: str | None = None, underlay: bool = True,
               underlay_dir: str | None = None) -> dict[str, Any]:
    result = get_trace(trace_id)
    await setup(backend)
    res = await tk.draw(backend, primitives(result), None)
    out: dict[str, Any] = {"ok": res.ok, "created": res.payload.get("created"),
                           "errors": res.payload.get("errors", [])[:10]}
    if underlay and result.get("image_path"):
        img = open_image(result["image_path"], result.get("page", 1))
        folder = underlay_dir or (str(Path(output_dxf).parent) if output_dxf else str(Path(result["image_path"]).parent))
        u = underlay_image(result, img, folder)
        r = await backend.insert_raster(u["path"], u["insert"][0], u["insert"][1], u["width_mm"],
                                        u["pixels"], LAYER_UNDERLAY)
        out["underlay"] = u["path"] if r.ok else None
        if not r.ok:
            out["underlay_error"] = r.error
    if output_dxf:
        Path(output_dxf).parent.mkdir(parents=True, exist_ok=True)
        saved = await backend.drawing_save_as_dxf(output_dxf)
        out["output_dxf"] = output_dxf if saved.ok else None
        if not saved.ok:
            out["ok"] = False
            out["errors"].append({"kind": "save_dxf", "error": saved.error})
    return out


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")
