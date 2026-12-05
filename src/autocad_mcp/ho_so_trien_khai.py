"""Ho so trien khai / Construction document set preparation.

Everything a drafter and a CAD admin do BEFORE drawing a construction document (CD) set,
written as data + pure functions so it can be tested without AutoCAD:

1. ``check_brief``       - is the information complete? Questions to ask, values that can be
                           inferred (stair risers from floor-to-floor height, pendant heights...).
2. ``classify_layers``   - map messy layer names (incl. bound-xref ``$0$`` layers) to the
                           office standard (US NCS v5 names, Vietnamese description).
3. ``default_sheet_plan`` / ``build_register`` - the sheet list, numbered automatically per
                           discipline prefix (KT, VS, QB, NT, QC...), checked for duplicates.
4. ``fit_scale`` / ``arrange_views`` - pick viewport scales from the allowed list per drawing
                           type and lay the views out on the sheet.
5. ``read_spec`` / ``spec_note`` - read the Excel spec; notes on drawings state the
                           specification (type + size + code), never the color or product
                           model, so the drawing cannot contradict the spec.
6. ``pendant_tags``      - mounting height tags (H=...) for decorative pendant lights.
7. ``assign_item_codes`` - furniture codes (G-01, B-01...) grouped by identical block or
                           SketchUp component.
8. ``DETAIL_TYPES``      - what each detail sheet type must show (views, notes, proposals).

The AutoCAD side (survey, cleanup, xref, layouts, sheet set, tables) is in ``ho_so_com``.
Units: millimeters. Sheet numbers and titles are Vietnamese; English terms follow US usage.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def fold(text: str) -> str:
    """Lowercase, strip Vietnamese diacritics, keep letters/digits separated by single spaces."""
    t = unicodedata.normalize("NFD", str(text)).replace("đ", "d").replace("Đ", "d")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def forbidden_path(path: str | None) -> bool:
    """Office rule: never use a file or folder whose name contains the word 'cu' ("cũ" = old)."""
    if not path:
        return False
    text = unicodedata.normalize("NFC", str(path)).lower()
    return re.search(r"(?<![^\W_])cũ(?![^\W_])", text) is not None


# ---------------------------------------------------------------------------
# 0. Workflow / Trinh tu
# ---------------------------------------------------------------------------

WORKFLOW: list[dict[str, str]] = [
    {"step": "1", "op": "survey", "vi": "Khao sat file DWG: layout, layer, xref, block, don vi, kich thuoc file",
     "en": "Survey the DWG: layouts, layers, xrefs, blocks, units"},
    {"step": "2", "op": "brief", "vi": "Danh gia thong tin du/thieu, lap danh sach cau hoi, suy luan gia tri (doc 2D truoc, roi 3D)",
     "en": "Check the brief, list open questions, infer what can be inferred (2D first, then 3D)"},
    {"step": "3", "op": "cleanup", "vi": "Don file: purge, audit, xoa layer xref da bind, gop layer ve chuan",
     "en": "Clean up: purge, audit, merge layers into the office standard"},
    {"step": "4", "op": "setup", "vi": "Tao layer chuan, text style va dim style annotative, danh sach ty le",
     "en": "Create standard layers, annotative text and dimension styles, scale list"},
    {"step": "5", "op": "export_xref", "vi": "Tach XREF nen (model) va gan XREF khung ten",
     "en": "Split the base plan into an xref and attach the title block xref"},
    {"step": "6", "op": "sheet_plan", "vi": "Lap danh muc trang (so trang tu dong theo hang muc)",
     "en": "Build the sheet register (automatic numbering per discipline)"},
    {"step": "7", "op": "layouts", "vi": "Tao layout, viewport theo ty le, khoa viewport, tieu de hinh",
     "en": "Create layouts and scaled, locked viewports with view titles"},
    {"step": "8", "op": "sheet_set", "vi": "Tao Sheet Set (.dst), bang danh muc ban ve",
     "en": "Create the sheet set (.dst) and the sheet list table"},
    {"step": "9", "op": "callout", "vi": "Khung callout chi tiet + ghi chu 'xem trang ...' tu cap nhat",
     "en": "Detail callout frames with self-updating sheet references"},
    {"step": "10", "op": "spec", "vi": "Doc spec Excel, ghi chu theo quy cach, bang vat lieu",
     "en": "Read the Excel spec, write specification-style notes, material schedule"},
]

# ---------------------------------------------------------------------------
# 1. Brief check / Danh gia thong tin
# ---------------------------------------------------------------------------

# Each item: key in the brief, when it is needed, the question, a suggested default.
BRIEF_ITEMS: list[dict[str, Any]] = [
    {"key": "project_name", "group": "project", "vi": "Ten du an?", "en": "Project name?"},
    {"key": "address", "group": "project", "vi": "Dia chi du an?", "en": "Project address?"},
    {"key": "issue_date", "group": "project", "vi": "Ngay phat hanh?", "en": "Issue date?"},
    {"key": "issue_purpose", "group": "project",
     "vi": "Muc dich phat hanh (trinh duyet / TK co so / thi cong / bao gia / hoan cong)?",
     "en": "Issued for (approval / design development / construction / pricing / as-built)?",
     "default": "thi cong"},
    {"key": "base_dwg", "group": "files", "vi": "File mat bang AutoCAD goc?", "en": "Base floor plan DWG?"},
    {"key": "model_3d", "group": "files", "vi": "File 3D (SketchUp) hoac PDF phoi canh?",
     "en": "3D model (SketchUp) or rendering PDF?"},
    {"key": "spec_xlsx", "group": "files", "vi": "File spec vat lieu Excel (co cot Ma)?",
     "en": "Material specification Excel (with a Code column)?"},
    {"key": "titleblock", "group": "files", "vi": "File khung ten cua cong ty (kho giay)?",
     "en": "Office title block file (sheet size)?"},
    {"key": "floor_levels", "group": "levels",
     "vi": "Cao do san hoan thien tung khu (FFL), co chenh cot (bac, ram, san vuon)?",
     "en": "Finished floor level of each zone, any level changes (steps, ramps, terrace)?"},
    {"key": "ceiling_heights", "group": "levels", "vi": "Cao do tran hoan thien tung khu?",
     "en": "Finished ceiling height of each zone?"},
    {"key": "floor_finishes", "group": "finishes", "vi": "Vat lieu lat san tung khu (quy cach, kich thuoc)?",
     "en": "Floor finish of each zone (type, size)?"},
    {"key": "wall_finishes", "group": "finishes", "vi": "Vat lieu hoan thien tuong?", "en": "Wall finishes?"},
    {"key": "ceiling_finishes", "group": "finishes", "vi": "Vat lieu tran (thach cao, tran tha, giu hien trang)?",
     "en": "Ceiling finishes (gypsum board, open ceiling, existing)?"},
    {"key": "owner_supplied", "group": "scope",
     "vi": "Thiet bi nao chu dau tu mua (may pha, tu mat, POS...)?",
     "en": "Which equipment is owner-furnished (espresso machine, refrigerators, POS...)?"},
    {"key": "mep_available", "group": "scope", "vi": "Co ban ve MEP khong, ai lam?",
     "en": "Are MEP drawings available, and by whom?"},
]

FEATURE_ITEMS: dict[str, list[dict[str, Any]]] = {
    "stair": [
        {"key": "stair_rise_mm", "group": "stair",
         "vi": "Chenh cao tong cua cau thang / bac (tu FFL duoi len FFL tren)?",
         "en": "Total rise of the stair (finished floor to finished floor)?"},
    ],
    "counter": [
        {"key": "counter_height_mm", "group": "counter",
         "vi": "Chieu cao quay (mat lam viec / mat ban khach)?",
         "en": "Counter heights (work surface / customer ledge)?", "default": 900},
        {"key": "counter_equipment", "group": "counter",
         "vi": "Danh sach thiet bi quay kem kich thuoc (may pha, may da, tu mat, sink...)?",
         "en": "Counter equipment list with sizes (espresso machine, ice maker, refrigerators, sink...)?"},
    ],
    "toilet": [
        {"key": "toilet_fixtures", "group": "toilet",
         "vi": "Thiet bi ve sinh (bon cau, lavabo, tieu nam) theo spec nao? Ve sinh nguoi khuyet tat?",
         "en": "Toilet fixtures per which spec? Accessible toilet room required?"},
        {"key": "toilet_tile", "group": "toilet", "vi": "Gach op lat ve sinh (quy cach, chieu cao op)?",
         "en": "Toilet wall and floor tile (size, wainscot height)?"},
    ],
    "pendant": [
        {"key": "pendant_rules", "group": "lighting",
         "vi": "Cao do treo den trang tri: tren ban tinh tu mat ban (de xuat 1100-1300?), khong co ban ben "
               "duoi tinh tu san (de xuat 2800-2900?). H do toi day den?",
         "en": "Decorative pendant mounting heights: above tables measured from the tabletop, elsewhere from "
               "the finished floor. Is H measured to the bottom of the fixture?"},
    ],
    "logo": [
        {"key": "logo_spec", "group": "signage",
         "vi": "Logo: vat lieu, kich thuoc, co den LED khong, cao do dinh vi tren vach?",
         "en": "Logo sign: material, size, illuminated or not, mounting height?"},
    ],
    "artwork": [
        {"key": "artwork_spec", "group": "artwork",
         "vi": "Tranh treo: kich thuoc, khung, vat lieu in, cao do tam tranh?",
         "en": "Artwork: size, frame, print media, center height?"},
    ],
    "planter": [
        {"key": "planter_spec", "group": "planter",
         "vi": "Bon cay: xay gach the hay gach ong, day 100 hay 200? O tang tret (tren dat) hay tren lau (tren san BTCT)? "
               "Chieu cao, vat lieu op mat ngoai, loai cay?",
         "en": "Planters: solid or hollow brick, 100 or 200 mm? On grade or on a suspended slab? Height, cladding, plants?"},
    ],
    "new_walls": [
        {"key": "floor_levels", "group": "levels",
         "vi": "Code cao do san hoan thien (FFL +0.000 tai dau, cac khu chenh bao nhieu)?",
         "en": "Finished floor level codes (where is +0.000, which zones step)?"},
    ],
    "furniture": [
        {"key": "furniture_codes", "group": "furniture",
         "vi": "Ma do roi theo quy tac nao (G = ghe, B = ban, SF = sofa...)? Ai danh ma: tu dong theo block/SketchUp?",
         "en": "Furniture code convention (G = chair, B = table, SF = sofa...)? Automatic from blocks/SketchUp?"},
    ],
}

STAIR_RISER_RANGE = (150.0, 175.0)
STAIR_TREAD_RANGE = (260.0, 300.0)
STAIR_STEP_RULE = 630.0  # 2R + T


def infer_stair(total_rise_mm: float) -> dict[str, Any]:
    """Number of risers, riser and tread from the total rise (2R + T ~= 630 mm)."""
    lo, hi = STAIR_RISER_RANGE
    n = max(1, math.ceil(total_rise_mm / hi))
    riser = total_rise_mm / n
    if riser < lo and n > 1:
        n -= 1
        riser = total_rise_mm / n
    tread = min(max(STAIR_STEP_RULE - 2 * riser, STAIR_TREAD_RANGE[0]), STAIR_TREAD_RANGE[1])
    return {"risers": n, "treads": max(n - 1, 0), "riser_mm": round(riser, 1), "tread_mm": round(tread),
            "run_mm": round(tread * max(n - 1, 0)),
            "note_vi": f"{n} bac, cao {riser:.0f}, rong mat bac {tread:.0f} (2R+T={2 * riser + tread:.0f})",
            "ok": lo <= riser <= hi}


# Pending the user's confirmation (question G-17 in the checklist document).
PENDANT_RULES = {
    "over_surface_mm": (1100.0, 1300.0),   # bottom of fixture above tabletop / counter top
    "free_mm": (2800.0, 2900.0),           # bottom of fixture above finished floor, nothing below
    "table_height_mm": 750.0,
    "bar_height_mm": 1050.0,
    "confirmed": False,
}


def pendant_height(over: str = "none", surface_mm: float | None = None,
                   rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """Mounting height H (finished floor to bottom of fixture) for one pendant."""
    r = {**PENDANT_RULES, **(rules or {})}
    if over in ("table", "ban", "counter", "quay", "bar"):
        base = surface_mm if surface_mm is not None else (
            r["bar_height_mm"] if over in ("bar", "counter", "quay") else r["table_height_mm"])
        lo, hi = r["over_surface_mm"]
        h = base + (lo + hi) / 2
        basis = f"mat {('quay' if over in ('bar', 'counter', 'quay') else 'ban')} {base:.0f} + {(lo + hi) / 2:.0f}"
    else:
        lo, hi = r["free_mm"]
        h = (lo + hi) / 2
        basis = "tinh tu san hoan thien"
    return {"H_mm": round(h / 10) * 10, "basis_vi": basis, "confirmed": bool(r.get("confirmed"))}


def pendant_tags(lights: list[dict[str, Any]], ceiling_mm: float | None = None,
                 rules: dict[str, Any] | None = None, text_height: float = 100.0,
                 layer: str = "E-LITE-IDEN") -> tuple[list[dict], list[dict]]:
    """Text primitives 'H=2850' beside each pendant + a report with warnings.

    lights: [{id?, x, y, over?: table|bar|none, surface_mm?, drop_mm? (fixture body height), H_mm?}]
    """
    prims, report = [], []
    for i, lt in enumerate(lights):
        if lt.get("H_mm") is not None:
            h = {"H_mm": float(lt["H_mm"]), "basis_vi": "theo ban ve", "confirmed": True}
        else:
            h = pendant_height(lt.get("over", "none"), lt.get("surface_mm"), rules)
        warn = []
        if ceiling_mm is not None:
            body = float(lt.get("drop_mm", 0.0))
            if h["H_mm"] + body > ceiling_mm:
                warn.append(f"H + than den {h['H_mm'] + body:.0f} > tran {ceiling_mm:.0f}")
        if not h["confirmed"]:
            warn.append("cao do theo de xuat, chua duoc xac nhan")
        prims.append({"kind": "text", "insert": [lt["x"] + text_height, lt["y"] + text_height],
                      "text": f"H={h['H_mm']:.0f}", "height": text_height, "layer": layer})
        report.append({"id": lt.get("id", f"L{i + 1}"), **h, "warnings": warn})
    return prims, report


def light_dims(points: list[list[float]], tolerance_mm: float = 50.0, offset_mm: float = 400.0,
               min_count: int = 2, layer: str = "A-ANNO-DIMS") -> list[dict[str, Any]]:
    """Chain dimensions light to light: rows (same y) get horizontal chains, columns (same x) vertical.

    Returns 'dim' primitives for ``architecture.draw``. Wall/grid tie-in dims are added by hand
    or from ``tie_to`` points placed in the list.
    """
    def groups(idx: int):
        pts = sorted(points, key=lambda p: p[idx])
        out, cur = [], []
        for p in pts:
            if cur and abs(p[idx] - cur[-1][idx]) > tolerance_mm:
                out.append(cur)
                cur = []
            cur.append(p)
        if cur:
            out.append(cur)
        return out

    prims = []
    for row in groups(1):
        if len(row) < min_count:
            continue
        row = sorted(row, key=lambda p: p[0])
        y = sum(p[1] for p in row) / len(row)
        for a, b in zip(row, row[1:]):
            prims.append({"kind": "dim", "p1": [a[0], y], "p2": [b[0], y], "dim_point": [a[0], y + offset_mm],
                          "layer": layer})
    for col in groups(0):
        if len(col) < min_count:
            continue
        col = sorted(col, key=lambda p: p[1])
        x = sum(p[0] for p in col) / len(col)
        for a, b in zip(col, col[1:]):
            prims.append({"kind": "dim", "p1": [x, a[1]], "p2": [x, b[1]], "dim_point": [x + offset_mm, a[1]],
                          "layer": layer})
    return prims


def check_brief(brief: dict[str, Any], features: list[str] | None = None) -> dict[str, Any]:
    """Which information is missing, what can be inferred, which files break office rules.

    brief: known values keyed like BRIEF_ITEMS / FEATURE_ITEMS. features: what the drawing and
    the 3D model show (stair, counter, toilet, pendant, logo, artwork, furniture) - from
    ``detect_features`` or stated by the user.
    """
    features = sorted(set(features or brief.get("features") or []))
    items = list(BRIEF_ITEMS)
    for f in features:
        items.extend(FEATURE_ITEMS.get(f, []))
    questions, answered, inferred, errors = [], [], [], []
    for it in items:
        val = brief.get(it["key"])
        if val in (None, "", [], {}):
            q = {k: it[k] for k in ("key", "group", "vi", "en")}
            if "default" in it:
                q["suggested"] = it["default"]
            questions.append(q)
        else:
            answered.append(it["key"])
    for key in ("base_dwg", "model_3d", "spec_xlsx", "titleblock"):
        if forbidden_path(brief.get(key)):
            errors.append({"key": key, "vi": f"File '{brief[key]}' co chu 'cu' trong ten: khong duoc dung.",
                           "en": "File name contains 'cũ' (old): not allowed by office rule."})
    if "stair" in features and brief.get("stair_rise_mm"):
        inferred.append({"key": "stair", **infer_stair(float(brief["stair_rise_mm"]))})
    elif "stair" in features and brief.get("floor_levels"):
        lv = brief["floor_levels"]
        if isinstance(lv, dict) and len(lv) >= 2:
            vals = sorted(float(v) for v in lv.values())
            rise = vals[-1] - vals[0]
            if rise > 0:
                inferred.append({"key": "stair", "from": "floor_levels", **infer_stair(rise)})
    if "pendant" in features:
        inferred.append({"key": "pendant_defaults", "table": pendant_height("table"),
                         "bar": pendant_height("bar"), "free": pendant_height("none")})
    if "counter" in features and not brief.get("counter_height_mm"):
        inferred.append({"key": "counter_height_mm", "value": 900,
                         "note_vi": "Mac dinh theo bo NTD: 900 = 750 than + 150 chan tu"})
    return {"features": features, "questions": questions, "answered": answered,
            "inferred": inferred, "errors": errors, "complete": not questions and not errors}


FEATURE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "stair": ("stair", "thang", "cau thang", "bac"),
    "counter": ("quay", "counter", "bar", "pour", "cswk"),
    "toilet": ("wc", "toilet", "ve sinh", "lavabo", "bon cau", "tieu nam", "urinal", "pfix"),
    "pendant": ("den treo", "den tha", "pendant", "chandelier", "den trang tri", "deco"),
    "logo": ("logo", "bien hieu", "signage", "chu noi"),
    "artwork": ("tranh", "artwork", "frame tranh", "painting"),
    "planter": ("bon cay", "planter"),
    "furniture": ("ghe", "ban", "chair", "table", "sofa", "stool", "furn"),
}


def detect_features(names: list[str]) -> list[str]:
    """Guess what the drawing contains from block and layer names (from ``survey``)."""
    found = set()
    for n in names:
        f = f" {fold(n)} "
        for feat, kws in FEATURE_KEYWORDS.items():
            if any(f" {k} " in f for k in kws):
                found.add(feat)
    return sorted(found)


# ---------------------------------------------------------------------------
# 2. Layers / Layer chuan (NCS v5 names, Vietnamese description)
# ---------------------------------------------------------------------------

# "user" = user-defined minor group: list in the project's NCS compliance statement.
STANDARD_LAYERS: dict[str, dict[str, Any]] = {
    "A-WALL": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.50, "desc": "Walls / Tuong"},
    "A-WALL-NEWW": {"color": 1, "linetype": "CONTINUOUS", "lineweight": 0.50, "desc": "New walls (red) / Tuong xay moi"},
    "A-WALL-DEMO": {"color": 1, "linetype": "DASHED", "lineweight": 0.25, "desc": "Walls to be demolished / Tuong pha do"},
    "A-WALL-PATT": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.09, "desc": "Wall hatch / Hatch tuong"},
    "A-COLS": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.50, "desc": "Columns / Cot"},
    "A-GRID": {"color": 1, "linetype": "CENTER", "lineweight": 0.18, "desc": "Grid lines / Truc dinh vi"},
    "A-GRID-IDEN": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Grid bubbles / Ky hieu truc"},
    "A-GRID-DIMS": {"color": 1, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Grid (main) dimensions / Dim truc chinh", "user": True},
    "A-DOOR": {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Doors / Cua di"},
    "A-GLAZ": {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Windows, glazing / Cua so, kinh"},
    "A-FLOR-STRS": {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Stairs / Cau thang"},
    "A-FLOR-PFIX": {"color": 5, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Plumbing fixtures / Thiet bi ve sinh"},
    "A-FLOR-CSWK": {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.35, "desc": "Casework, counters / Quay, tu"},
    "A-FLOR-OVHD": {"color": 8, "linetype": "HIDDEN", "lineweight": 0.18, "desc": "Overhead items / Net khuat phia tren"},
    "A-FLOR-PATT": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.09, "desc": "Floor finish hatch / Hatch vat lieu san"},
    "A-EQPM-FIXD": {"color": 5, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Fixed equipment / Thiet bi co dinh"},
    "A-FURN": {"color": 6, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Furniture / Do roi"},
    "A-FURN-IDEN": {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Furniture codes / Ma do roi"},
    "A-CLNG": {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Ceiling / Tran"},
    "A-CLNG-PATT": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.09, "desc": "Ceiling hatch / Hatch tran"},
    "A-ELEV-OTLN": {"color": 4, "linetype": "CONTINUOUS", "lineweight": 0.35, "desc": "Elevation outline / Duong bao mat dung"},
    "A-ELEV-PATT": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.09, "desc": "Elevation hatch / Hatch mat dung"},
    "A-SECT-MCUT": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.50, "desc": "Section: cut lines / Net cat"},
    "A-SECT-MBND": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Section: beyond / Net thay"},
    "A-DETL": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Details / Chi tiet"},
    "A-DETL-PATT": {"color": 8, "linetype": "CONTINUOUS", "lineweight": 0.09, "desc": "Detail hatch / Hatch vat lieu chi tiet"},
    "A-ANNO-DIMS": {"color": 1, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Dimensions / Kich thuoc chi tiet"},
    "A-ANNO-TEXT": {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Text / Chu"},
    "A-ANNO-NOTE": {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Notes / Ghi chu"},
    "A-ANNO-SYMB": {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Symbols, callouts / Ky hieu, callout"},
    "A-ANNO-NPLT": {"color": 6, "linetype": "CONTINUOUS", "lineweight": 0.18, "plot": False, "desc": "Non-plotting info / Thong tin khong in"},
    "E-LITE": {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Lighting fixtures / Den"},
    "E-LITE-DECO": {"color": 30, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Decorative lighting / Den trang tri", "user": True},
    "E-LITE-IDEN": {"color": 2, "linetype": "CONTINUOUS", "lineweight": 0.18, "desc": "Lighting tags, H= / Ma den, cao do treo"},
    "L-PLNT-BEDS": {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.35, "desc": "Planters / Bon cay"},
    "L-PLNT": {"color": 3, "linetype": "CONTINUOUS", "lineweight": 0.13, "desc": "Plants / Cay xanh"},
    "G-ANNO-TTLB": {"color": 7, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Title block / Khung ten"},
    "G-ANNO-NPLT": {"color": 6, "linetype": "CONTINUOUS", "lineweight": 0.18, "plot": False, "desc": "Viewports, non-plotting / Viewport, khong in"},
    "G-ANNO-REVS": {"color": 1, "linetype": "CONTINUOUS", "lineweight": 0.25, "desc": "Revision clouds / Dam may chinh sua"},
}

# (regex on folded name, target). First match wins, so specific rules go first.
LAYER_RULES: list[tuple[str, str]] = [
    (r"\b(vport|viewport|khung nhin)\b", "G-ANNO-NPLT"),
    (r"\b(khung ten|title ?block|ttlb|khung ban ve|frame)\b", "G-ANNO-TTLB"),
    (r"\b(revision|revcloud|cloud|dam may)\b", "G-ANNO-REVS"),
    (r"\b(npl?t|no ?plot|khong in)\b", "A-ANNO-NPLT"),
    (r"\b(dim|dims|dimension|kich thuoc|kt)\b.*\b(truc|grid|chinh|tong|main)\b", "A-GRID-DIMS"),
    (r"\b(truc|grid|main)\b.*\b(dim|dims|kich thuoc)\b", "A-GRID-DIMS"),
    (r"\b(dim|dims|dimension|kich thuoc)\b", "A-ANNO-DIMS"),
    (r"\b(bubble|ky hieu truc|grid tag|iden)\b", "A-GRID-IDEN"),
    (r"\b(truc|grid|axis|axes)\b", "A-GRID"),
    (r"\b(hatch|patt|pattern|vat lieu|mat lieu)\b.*\b(san|floor|flor)\b", "A-FLOR-PATT"),
    (r"\b(san|floor|flor)\b.*\b(hatch|patt|pattern|vat lieu)\b", "A-FLOR-PATT"),
    (r"\b(hatch|patt|pattern)\b.*\b(tuong|wall)\b", "A-WALL-PATT"),
    (r"\b(tuong|wall)\b.*\b(hatch|patt|pattern)\b", "A-WALL-PATT"),
    (r"\b(hatch|patt|pattern)\b.*\b(tran|ceiling|clng)\b", "A-CLNG-PATT"),
    (r"\b(tran|ceiling|clng)\b.*\b(hatch|patt|pattern)\b", "A-CLNG-PATT"),
    (r"\b(hatch|patt|pattern|vat lieu|mat lieu)\b", "A-DETL-PATT"),
    (r"\b(pha do|demo|demolish|thao do|dap pha)\b", "A-WALL-DEMO"),
    (r"\b(tuong|wall)\b.*\b(moi|new|neww)\b", "A-WALL-NEWW"),
    (r"\b(xay moi|new wall)\b", "A-WALL-NEWW"),
    (r"\b(tuong|wall|walls|xay)\b", "A-WALL"),
    (r"\b(cot|column|columns|cols)\b", "A-COLS"),
    (r"\b(cua so|window|windows|glaz|kinh)\b", "A-GLAZ"),
    (r"\b(cua|door|doors)\b", "A-DOOR"),
    (r"\b(cau thang|stair|stairs|strs|bac thang)\b", "A-FLOR-STRS"),
    (r"\b(ve sinh|wc|toilet|sanitary|lavabo|plumb|pfix|tbvs)\b", "A-FLOR-PFIX"),
    (r"\b(den treo|den tha|pendant|chandelier|den trang tri|deco)\b", "E-LITE-DECO"),
    (r"\b(den|light|lights|lite|lamp|lighting)\b", "E-LITE"),
    (r"\b(quay|counter|casework|cswk|tu bep|tu ke)\b", "A-FLOR-CSWK"),
    (r"\b(thiet bi|equipment|equip|eqpm|may)\b", "A-EQPM-FIXD"),
    (r"\b(noi that|furniture|furn|ghe|chair|sofa|stool|ban ghe|do roi)\b", "A-FURN"),
    (r"\b(tran|ceiling|clng|rcp)\b", "A-CLNG"),
    (r"\b(khuat|hidden|hidd|overhead|ovhd|chieu)\b", "A-FLOR-OVHD"),
    (r"\b(mat cat|section|sect|cut)\b", "A-SECT-MCUT"),
    (r"\b(net thay|beyond|visible|thay)\b", "A-SECT-MBND"),
    (r"\b(mat dung|elevation|elev)\b", "A-ELEV-OTLN"),
    (r"\b(chi tiet|detail|detl)\b", "A-DETL"),
    (r"\b(ghi chu|note|notes|leader)\b", "A-ANNO-NOTE"),
    (r"\b(text|chu|txt|font)\b", "A-ANNO-TEXT"),
    (r"\b(ky hieu|symbol|symb|callout|tag)\b", "A-ANNO-SYMB"),
    (r"\b(bon cay|planter|planters)\b", "L-PLNT-BEDS"),
    (r"\b(cay|tree|trees|plant|plnt|landscape|canh quan)\b", "L-PLNT"),
]

NCS_PATTERN = re.compile(r"^[A-Z]-[A-Z]{4}(-[A-Z]{4})*$")
KEEP_LAYERS = {"0", "DEFPOINTS"}


def classify_layer(name: str) -> dict[str, Any]:
    """Target standard layer for one existing layer name."""
    if "|" in name:
        return {"layer": name, "action": "skip", "reason": "xref-dependent layer (belongs to an attached xref)"}
    if name.upper() in KEEP_LAYERS:
        return {"layer": name, "action": "keep"}
    bound = "$0$" in name
    core = name.split("$0$")[-1] if bound else name
    if core in STANDARD_LAYERS:
        return {"layer": name, "action": "merge" if bound else "keep", "target": core, "bound_xref": bound}
    if NCS_PATTERN.match(core):
        return {"layer": name, "action": "review", "target": core, "bound_xref": bound,
                "reason": "NCS-style name not in the office standard list"}
    f = fold(core)
    for pattern, target in LAYER_RULES:
        if re.search(pattern, f):
            return {"layer": name, "action": "merge", "target": target, "bound_xref": bound,
                    "rule": pattern}
    return {"layer": name, "action": "review", "target": None, "bound_xref": bound,
            "reason": "no rule matched: ask the user"}


def classify_layers(names: list[str]) -> dict[str, Any]:
    """Mapping old layer -> standard layer, plus the layers that need the user's decision."""
    rows = [classify_layer(n) for n in names]
    mapping = {r["layer"]: r["target"] for r in rows if r["action"] == "merge"}
    review = [r for r in rows if r["action"] == "review"]
    return {"mapping": mapping, "review": review, "rows": rows,
            "bound_xref_layers": [r["layer"] for r in rows if r.get("bound_xref")],
            "summary": {"total": len(rows), "merge": len(mapping), "review": len(review)}}


# ---------------------------------------------------------------------------
# 3. Sheet register / Danh muc ban ve
# ---------------------------------------------------------------------------

# Order = order in the set. Prefixes follow the NTD sample set; VS and MEP prefixes await
# the user's confirmation (question A-1).
DISCIPLINES: list[dict[str, str]] = [
    {"prefix": "HT", "vi": "Hang muc hien trang", "en": "Existing conditions"},
    {"prefix": "KT", "vi": "Hang muc kien truc", "en": "Architectural"},
    {"prefix": "TR", "vi": "Hang muc tran den", "en": "Ceilings and lighting"},
    {"prefix": "VS", "vi": "Hang muc ve sinh", "en": "Toilet rooms"},
    {"prefix": "QB", "vi": "Hang muc quay bar", "en": "Bar counter"},
    {"prefix": "QP", "vi": "Hang muc quay pour", "en": "Pour-over counter"},
    {"prefix": "KT1", "vi": "Hang muc do lien tuong", "en": "Built-in millwork"},
    {"prefix": "KT2", "vi": "Hang muc den tran", "en": "Ceiling lighting features"},
    {"prefix": "CX", "vi": "Hang muc bon cay", "en": "Planters"},
    {"prefix": "NT", "vi": "Hang muc do roi", "en": "Loose furniture"},
    {"prefix": "QC", "vi": "Hang muc logo quang cao", "en": "Signage and graphics"},
    {"prefix": "DN", "vi": "Hang muc dien", "en": "Electrical"},
    {"prefix": "CN", "vi": "Hang muc cap thoat nuoc", "en": "Plumbing"},
    {"prefix": "DH", "vi": "Hang muc dieu hoa thong gio", "en": "HVAC"},
]

# Allowed scales (denominators) per view type, preferred first.
SCALES: dict[str, list[int]] = {
    "plan": [75, 100, 50],          # overall plans @A3 (NTD: 1/75)
    "toilet": [40, 50],             # toilet room details
    "counter": [25, 30, 35, 40, 50],
    "elevation": [25, 30, 35, 40, 50],
    "furniture": [10, 15, 20, 25],
    "detail": [1, 2, 5, 10],        # enlarged connection / section details
    "signage": [10, 20, 25, 50],
    "facade": [50, 75, 100],
}


def _sheet(prefix: str, title: str, views: list[dict] | None = None, key: str | None = None,
           **extra) -> dict[str, Any]:
    return {"prefix": prefix, "title": title, "views": views or [], "key": key or fold(f"{prefix} {title}").replace(" ", "-"),
            **extra}


def _view(name: str, kind: str, **extra) -> dict[str, Any]:
    return {"name": name, "kind": kind, **extra}


CEILING_LAYERS = ["A-CLNG", "A-CLNG-PATT"]
SCREEN_TRANSPARENCY = 70  # percent; ceiling plots light grey so the lights read clearly


def default_sheet_plan(scope: dict[str, Any]) -> list[dict[str, Any]]:
    """Sheet list in the order of the NTD sample set, built from the project scope.

    scope: {existing?: true, demolition?: true, facade?: true, decorative_lights?: bool,
            wall_finish?: true, toilets?: [{name}], counters?: [{prefix, name, segments: [..]}],
            built_ins?: [names], ceiling_features?: [names], furniture?: [codes], signage?: [names],
            artwork?: [names]}
    """
    s: list[dict[str, Any]] = []
    kt = "KT"
    # HT: existing conditions (demolition is drawn on the existing plan)
    if scope.get("existing", True):
        s.append(_sheet("HT", "MAT BANG HIEN TRANG", [_view("MAT BANG HIEN TRANG", "plan")], key="ht-mb"))
    if scope.get("demolition", True):
        s.append(_sheet("HT", "MAT BANG THAO DO", [_view("MAT BANG THAO DO", "plan")], key="ht-thao-do"))
    # KT: new construction
    s.append(_sheet(kt, "MAT BANG TUONG XAY MOI", [_view("MAT BANG TUONG XAY MOI", "plan")], key="kt-tuong-moi",
                    rules=["Tuong xay moi layer A-WALL-NEWW (net in do), khoanh may vi tri tuong moi",
                           "Dim day du tuong bao + tuong moi, code cao do san (FFL) tung khu"]))
    s.append(_sheet(kt, "MAT BANG BO TRI VAT DUNG", [_view("MAT BANG BO TRI VAT DUNG", "plan")], key="mb-tong-the",
                    rules=["Chi the hien bo tri vat dung; dim truc + dim tong",
                           "Khoanh may + callout cac vung trien khai: ve sinh, thang bo, quay, bon cay..."]))
    s.append(_sheet(kt, "MAT BANG HOAN THIEN SAN", [_view("MAT BANG HOAN THIEN SAN", "plan")]))
    if scope.get("wall_finish", True):
        s.append(_sheet(kt, "MAT BANG HOAN THIEN TUONG", [_view("MAT BANG HOAN THIEN TUONG", "plan")]))
    if scope.get("facade", True):
        s.append(_sheet(kt, "MAT TIEN", [_view("MAT TIEN", "facade")]))
    # TR: ceilings and lighting
    s.append(_sheet("TR", "MAT BANG BO TRI TRAN", [_view("MAT BANG BO TRI TRAN", "plan")], key="tr-tran",
                    rules=["Code cao do tran tung khu, vat lieu tran theo ma spec"]))
    for cd in scope.get("ceiling_details", []) or []:
        s.append(_sheet("TR", f"CHI TIET TRAN {cd.upper()}", [_view("MAT BANG", "toilet"), _view("MAT CAT 1", "detail"),
                                                             _view("MAT CAT 2", "detail")],
                        rules=["Trien khai tu file 3D: code dong tran, khung xuong, chi tiet giat cap"]))
    s.append(_sheet("TR", "MAT BANG DINH VI DEN", [_view("MAT BANG DINH VI DEN", "plan", screen_layers=CEILING_LAYERS)],
                    key="tr-den", rules=["Layer tran in mo trong viewport (transparency)",
                                         "Dim den toi den, den toi tuong / truc"]))
    if scope.get("floor_wall_lights", True):
        s.append(_sheet("TR", "MAT BANG BO TRI DEN SAN - TUONG", [_view("MAT BANG BO TRI DEN SAN - TUONG", "plan")]))
    if scope.get("decorative_lights"):
        s.append(_sheet("TR", "MAT BANG DEN TRANG TRI VA CAO DO TREO",
                        [_view("MAT BANG DEN TRANG TRI", "plan", screen_layers=CEILING_LAYERS)], key="mb-den-trang-tri",
                        rules=["Ghi H=... canh moi den trang tri"]))
    if scope.get("stair"):
        s.append(_sheet(kt, "CHI TIET THANG BO", [_view("MAT BANG THANG", "toilet"), _view("MAT CAT THANG", "toilet"),
                                                  _view("CHI TIET BAC", "detail")], key="kt-thang"))

    for wc in scope.get("toilets", []) or []:
        name = wc.get("name", "VE SINH").upper()
        s.append(_sheet("VS", f"MAT BANG {name}", [
            _view(f"MAT BANG BO TRI {name}", "toilet"), _view(f"MAT BANG LAT SAN {name}", "toilet")],
            key=fold(f"vs {name} mb").replace(" ", "-")))
        s.append(_sheet("VS", f"MAT DUNG {name}", [
            _view(f"MAT DUNG {c}", "toilet") for c in ("A", "B", "C", "D")],
            key=fold(f"vs {name} md").replace(" ", "-")))

    for c in scope.get("counters", []) or []:
        p, name = c.get("prefix", "QB"), c.get("name", "QUAY BAR").upper()
        s.append(_sheet(p, f"MAT BANG {name}", [_view(f"MAT BANG {name}", "counter", markers=True)],
                        key=fold(f"{p} mb").replace(" ", "-")))
        s.append(_sheet(p, f"MAT DUNG {name} A - KHACH NHIN VAO",
                        [_view("MAT DUNG A", "elevation")], key=fold(f"{p} md a").replace(" ", "-")))
        for seg in c.get("segments", ["B"]):
            s.append(_sheet(p, f"MAT DUNG {name} {seg} - NHAN VIEN NHIN RA", [
                _view(f"MAT DUNG KHONG CANH {seg}", "elevation"), _view(f"MAT DUNG {seg}", "elevation")],
                key=fold(f"{p} md {seg}").replace(" ", "-")))
        s.append(_sheet(p, f"MAT CAT {name}", [_view("MAT CAT 1", "elevation"), _view("CHI TIET", "detail")],
                        key=fold(f"{p} mc").replace(" ", "-")))

    for b in scope.get("built_ins", []) or []:
        s.append(_sheet("KT1", f"CHI TIET {b.upper()}", [_view("MAT DUNG", "elevation"),
                                                       _view("MAT CAT", "elevation"), _view("CHI TIET", "detail")]))
    for cf in scope.get("ceiling_features", []) or []:
        s.append(_sheet("KT2", f"CHI TIET {cf.upper()}", [_view("MAT BANG", "elevation"), _view("MAT CAT", "elevation")]))
    if scope.get("planters"):
        s.append(_sheet("CX", "MAT BANG DINH VI BON CAY", [_view("MAT BANG DINH VI BON CAY", "plan")], key="cx-mb"))
        for code in scope["planters"]:
            s.append(_sheet("CX", f"CHI TIET BON CAY {code}", [_view("MAT BANG", "furniture"), _view("MAT DUNG", "furniture"),
                                                               _view("MAT CAT CAU TAO", "furniture"),
                                                               _view("PHOI CANH 3D (NEU CO)", "furniture")]))
    if scope.get("furniture"):
        s.append(_sheet("NT", "MAT BANG BO TRI NOI THAT", [_view("MAT BANG DINH VI DO ROI", "plan")], key="nt-mb"))
        for code in scope["furniture"]:
            s.append(_sheet("NT", f"CHI TIET {code}", [_view("MAT BANG", "furniture"), _view("MAT DUNG", "furniture"),
                                                       _view("MAT BEN", "furniture"), _view("CHI TIET LIEN KET", "detail")]))
    if scope.get("signage") or scope.get("artwork"):
        s.append(_sheet("QC", "MAT BANG DINH VI LOGO - TRANH", [_view("MAT BANG DINH VI", "plan")], key="qc-mb"))
        for lg in scope.get("signage", []) or []:
            s.append(_sheet("QC", f"CHI TIET LOGO {lg.upper()}", [_view("MAT DUNG DINH VI", "signage"),
                                                                 _view("CHI TIET CAU TAO", "detail")]))
        for art in scope.get("artwork", []) or []:
            s.append(_sheet("QC", f"CHI TIET TRANH {art.upper()}", [_view("MAT DUNG DINH VI", "signage"),
                                                                   _view("CHI TIET KHUNG", "detail")]))
    return s


def build_register(sheets: list[dict[str, Any]], covers: bool = True, start: int = 1,
                   digits: int = 2) -> dict[str, Any]:
    """Number sheets per prefix (KT-01, KT-02, QB-01...) in discipline order; add category covers.

    A sheet may carry a fixed ``number``; duplicates and missing keys are reported, never silently fixed.
    """
    order = {d["prefix"]: i for i, d in enumerate(DISCIPLINES)}
    names = {d["prefix"]: d for d in DISCIPLINES}
    by_prefix: dict[str, list[dict]] = {}
    for sh in sheets:
        by_prefix.setdefault(sh["prefix"], []).append(dict(sh))
    out: list[dict[str, Any]] = [{"number": "KT-00", "title": "DANH MUC BAN VE", "prefix": "KT", "key": "danh-muc",
                                  "views": [], "kind": "index"}]
    problems: list[str] = []
    for prefix in sorted(by_prefix, key=lambda p: order.get(p, 99)):
        if covers:
            d = names.get(prefix, {"vi": f"Hang muc {prefix}"})
            out.append({"number": "--", "title": d["vi"].upper(), "prefix": prefix, "kind": "cover",
                        "key": f"bia-{prefix.lower()}", "views": []})
        n = start
        for sh in by_prefix[prefix]:
            if not sh.get("number"):
                sh["number"] = f"{prefix}-{n:0{digits}d}"
            n += 1
            sh.setdefault("kind", "sheet")
            out.append(sh)
    seen_num: dict[str, str] = {}
    seen_key: dict[str, str] = {}
    for sh in out:
        if sh["number"] != "--":
            if sh["number"] in seen_num:
                problems.append(f"Trung so trang {sh['number']}: '{seen_num[sh['number']]}' va '{sh['title']}'")
            seen_num[sh["number"]] = sh["title"]
        if sh["key"] in seen_key:
            problems.append(f"Trung khoa tham chieu '{sh['key']}'")
        seen_key[sh["key"]] = sh["number"]
        if re.match(r"^\d+\s*\.", sh["title"]):
            problems.append(f"Ten trang co so thu tu layout lot vao: '{sh['title']}'")
    for i, sh in enumerate(out):
        sh["order"] = i + 1
        sh["layout_name"] = layout_name(sh)
    return {"sheets": out, "problems": problems, "count": len(out)}


def layout_name(sheet: dict[str, Any]) -> str:
    """Layout tab name: 'QB-03 MAT DUNG QUAY BAR B'. Covers keep their order number for sorting."""
    illegal = r'[<>/\\":;?*|,=`]'
    if sheet["number"] == "--":
        name = f"{sheet.get('order', 0):02d} BIA {sheet['title']}"
    else:
        name = f"{sheet['number']} {sheet['title']}"
    return re.sub(illegal, "-", name)[:255]


def find_sheet(register: dict[str, Any], key: str) -> dict[str, Any] | None:
    for sh in register.get("sheets", []):
        if sh["key"] == key or sh["number"] == key:
            return sh
    return None


def reference_text(label: str, register: dict[str, Any], key: str) -> str:
    """'CHI TIET VE SINH - XEM TRANG VS-01' from the register (refresh after renumbering)."""
    sh = find_sheet(register, key)
    num = sh["number"] if sh else "??"
    return f"{label}\\PXEM TRANG {num}"


def load_register(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_register(register: dict[str, Any], path: str) -> str:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(register, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 4. Scales and sheet layout / Ty le va dan trang
# ---------------------------------------------------------------------------

# A3 landscape; drawing area excludes the title block strips (measured on the NTD set:
# bottom strip ~27 mm, right strip ~10 mm, binding margin left ~22 mm).
SHEETS: dict[str, dict[str, Any]] = {
    "A3": {"paper": (420.0, 297.0), "area": (25.0, 37.0, 390.0, 287.0),
           "media": "ISO_full_bleed_A3_(420.00_x_297.00_MM)"},
    "A1": {"paper": (841.0, 594.0), "area": (40.0, 70.0, 790.0, 580.0),
           "media": "ISO_full_bleed_A1_(841.00_x_594.00_MM)"},
}
VIEW_TITLE_BAND = 14.0  # mm under each viewport for the view title + scale
VIEW_GAP = 8.0


def fit_scale(model_w: float, model_h: float, box_w: float, box_h: float,
              allowed: list[int]) -> int | None:
    """Largest drawing (smallest denominator) of ``allowed`` that fits the box (paper mm)."""
    for d in sorted(allowed):
        if model_w / d <= box_w and model_h / d <= box_h:
            return d
    return None


def _grids(n: int) -> list[tuple[int, int]]:
    out = {(1, n), (n, 1)}
    for r in range(1, n + 1):
        c = math.ceil(n / r)
        out.add((r, c))
    return sorted(out)


def arrange_views(views: list[dict[str, Any]], sheet: str = "A3",
                  allowed: list[int] | None = None, same_scale: bool = True) -> dict[str, Any]:
    """Place views (model extents in mm) on a sheet with one scale for all (like NTD QB-02).

    views: [{name, kind, extents: [minx, miny, maxx, maxy]}]. Returns viewports with paper center,
    paper size, model center and scale; tries every row x column grid and keeps the largest scale.
    """
    spec = SHEETS[sheet]
    x0, y0, x1, y1 = spec["area"]
    if not views:
        return {"viewports": [], "scale": None, "grid": None}
    kinds = {v.get("kind", "plan") for v in views}
    if allowed is None:
        sets = [set(SCALES.get(k, SCALES["plan"])) for k in kinds]
        common = set.intersection(*sets) if sets else set()
        allowed = sorted(common or set().union(*sets))
    best = None
    for rows, cols in _grids(len(views)):
        cw = (x1 - x0 - VIEW_GAP * (cols - 1)) / cols
        ch = (y1 - y0 - VIEW_GAP * (rows - 1)) / rows - VIEW_TITLE_BAND
        if cw <= 0 or ch <= 0:
            continue
        scales = []
        for v in views:
            ex = v["extents"]
            scales.append(fit_scale(ex[2] - ex[0], ex[3] - ex[1], cw, ch, allowed))
        if None in scales:
            continue
        score = max(scales)
        # tie-break: cells whose shape matches the views (wide elevations stack in rows, like NTD)
        fit = sum(abs(math.log((cw / ch) / max((v["extents"][2] - v["extents"][0]) /
                                               max(v["extents"][3] - v["extents"][1], 1e-6), 1e-6)))
                  for v in views)
        if best is None or (score, fit) < (best[0], best[6]):
            best = (score, rows, cols, cw, ch, scales, fit)
    if best is None:
        return {"viewports": [], "scale": None, "grid": None,
                "error": f"Khong vua kho {sheet} voi ty le {allowed}: tach trang hoac doi ty le."}
    score, rows, cols, cw, ch, scales, _fit = best
    vps = []
    for i, v in enumerate(views):
        r, c = divmod(i, cols)
        d = score if same_scale else scales[i]
        ex = v["extents"]
        w, h = (ex[2] - ex[0]) / d, (ex[3] - ex[1]) / d
        cx = x0 + c * (cw + VIEW_GAP) + cw / 2
        top = y1 - r * (ch + VIEW_TITLE_BAND + VIEW_GAP)
        cy = top - ch / 2
        vps.append({"name": v["name"], "scale": d, "paper_center": [round(cx, 2), round(cy, 2)],
                    "paper_size": [round(w + 4, 2), round(h + 4, 2)],
                    "model_center": [(ex[0] + ex[2]) / 2, (ex[1] + ex[3]) / 2],
                    "title_at": [round(cx - w / 2, 2), round(cy - h / 2 - 8, 2)],
                    "title": f"{v['name']}", "scale_text": f"TL: 1/{d}",
                    **({"screen_layers": v["screen_layers"]} if v.get("screen_layers") else {})})
    return {"viewports": vps, "scale": score if same_scale else None, "grid": [rows, cols], "sheet": sheet}


# ---------------------------------------------------------------------------
# 5. Spec (Excel) / Spec vat lieu
# ---------------------------------------------------------------------------

SPEC_COLUMNS: dict[str, tuple[str, ...]] = {
    "code": ("ma", "ma vat lieu", "code", "ky hieu", "ma vl"),
    "name": ("mo ta", "description", "ten", "ten vat lieu", "hang muc", "vat lieu"),
    "area": ("khu vuc", "area", "vi tri", "location"),
    "type": ("kieu", "chung loai", "kieu chung loai", "model", "type", "model no type"),
    "size": ("kich co", "kich thuoc", "quy cach", "size", "kich co mm", "size mm"),
    "supplier": ("nha cung cap", "supplier"),
    "manufacturer": ("nha san xuat", "manufacturer"),
    "color": ("mau", "mau sac", "color", "colour"),
    "qty": ("so luong", "unit", "qty"),
}


def _match_header(cell: Any) -> str | None:
    f = fold(cell or "")
    if not f:
        return None
    for key, names in SPEC_COLUMNS.items():
        if any(f == n or f.startswith(n + " ") for n in names):
            return key
    return None


def read_spec(path: str, sheet: str | None = None, max_header_row: int = 15) -> dict[str, Any]:
    """Rows of the Excel spec as dicts (code, name, area, type, size, ...)."""
    if forbidden_path(path):
        raise ValueError(f"File co chu 'cu' trong ten, khong duoc dung: {path}")
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    header_idx, cols = None, {}
    for i, row in enumerate(rows[:max_header_row]):
        found = {}
        for j, cell in enumerate(row):
            k = _match_header(cell)
            if k and k not in found:
                found[k] = j
        if len(found) >= 3 and ("name" in found or "code" in found):
            header_idx, cols = i, found
            break
    if header_idx is None:
        return {"rows": [], "columns": {}, "error": "Khong tim thay dong tieu de (Ma / Mo ta / Quy cach...)."}
    out, section = [], None
    for row in rows[header_idx + 1:]:
        vals = {k: row[j] if j < len(row) else None for k, j in cols.items()}
        if all(v in (None, "") for v in vals.values()):
            continue
        non_empty = [v for v in row if v not in (None, "")]
        if len(non_empty) == 1 and isinstance(non_empty[0], str):
            section = non_empty[0].strip()  # e.g. "A. TRAN", "B. TUONG"
            continue
        rec = {k: (str(v).strip() if v is not None else "") for k, v in vals.items()}
        rec["section"] = section
        out.append(rec)
    missing_code = sum(1 for r in out if not r.get("code"))
    return {"rows": out, "columns": cols, "sheet": ws.title,
            "warnings": ([f"{missing_code} dong khong co Ma: ban ve khong tham chieu duoc."] if missing_code else [])}


NOTE_TEMPLATE = "{name} {size}, mau theo thiet ke chon ({code})"


def spec_note(row: dict[str, Any], template: str = NOTE_TEMPLATE) -> str:
    """Specification-style note: type + size + code. Never color or product model."""
    size = (row.get("size") or "").strip()
    if size and fold(size) in ("theo kich thuoc thuc te", "theo thuc te"):
        size = ""
    text = template.format(name=(row.get("name") or "").strip(), size=size, code=(row.get("code") or "").strip())
    text = re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", text)).replace("()", "").strip(" ,")
    return text


def spec_table_rows(rows: list[dict[str, Any]], columns: tuple[str, ...] = ("code", "name", "area", "size")) -> list[list[str]]:
    header = {"code": "MA", "name": "VAT LIEU", "area": "KHU VUC", "size": "QUY CACH",
              "type": "CHUNG LOAI", "supplier": "NHA CUNG CAP"}
    return [[header.get(c, c.upper()) for c in columns]] + [[r.get(c, "") for c in columns] for r in rows]


# ---------------------------------------------------------------------------
# 6. Furniture codes / Danh ma do roi
# ---------------------------------------------------------------------------

ITEM_PREFIX_RULES: list[tuple[str, str]] = [
    (r"\b(sofa|bang|ghe bang|bench|banquette)\b", "GB"),
    (r"\b(bar stool|stool|ghe bar|ghe dau)\b", "GD"),
    (r"\b(ghe|chair|armchair)\b", "G"),
    (r"\b(ban bar|bar table)\b", "BB"),
    (r"\b(ban|table)\b", "B"),
    (r"\b(ke|shelf|shelving)\b", "K"),
    (r"\b(chau cay|planter|pot)\b", "CC"),
]


def item_prefix(name: str, default: str = "NT") -> str:
    f = fold(name)
    for pattern, prefix in ITEM_PREFIX_RULES:
        if re.search(pattern, f):
            return prefix
    return default


def assign_item_codes(items: list[dict[str, Any]], prefixes: dict[str, str] | None = None) -> dict[str, Any]:
    """Group identical items (same block / SketchUp definition) and give each group a code.

    items: [{definition, x?, y?, handle?}] - one per placed instance. Identical definition ->
    same code. prefixes: optional {definition: prefix} overrides from the user.
    """
    prefixes = prefixes or {}
    groups: dict[str, list[dict]] = {}
    for it in items:
        groups.setdefault(it["definition"], []).append(it)
    counters: dict[str, int] = {}
    codes, review = [], []
    for definition in sorted(groups, key=lambda d: (item_prefix(prefixes.get(d, d)), d)):
        p = prefixes.get(definition) or item_prefix(definition)
        counters[p] = counters.get(p, 0) + 1
        code = f"{p}-{counters[p]:02d}"
        anonymous = bool(re.match(r"^\*?[UuXxDd]\d+$", definition)) or definition.lower().startswith(("a$c", "*u"))
        row = {"code": code, "definition": definition, "count": len(groups[definition]),
               "instances": groups[definition]}
        if anonymous or p == "NT":
            review.append({"definition": definition, "code": code,
                           "reason": "anonymous/unnamed block or unknown type: ask the user"})
        codes.append(row)
    return {"codes": codes, "review": review, "total_instances": len(items)}


def item_tag_prims(codes: dict[str, Any], text_height: float = 120.0, layer: str = "A-FURN-IDEN") -> list[dict]:
    prims = []
    for row in codes["codes"]:
        for inst in row["instances"]:
            if "x" in inst and "y" in inst:
                prims.append({"kind": "text", "insert": [inst["x"], inst["y"]], "text": row["code"],
                              "height": text_height, "layer": layer})
    return prims


# ---------------------------------------------------------------------------
# 7. Detail sheet types / Noi dung bat buoc tung loai chi tiet
# ---------------------------------------------------------------------------

DETAIL_TYPES: dict[str, dict[str, Any]] = {
    "counter": {
        "vi": "Chi tiet quay",
        "views": ["Mat bang cong nang + ky hieu huong nhin (A khach nhin vao, B nhan vien nhin ra) + mat cat",
                  "Mat dung A (be mat op quay, phia khach)",
                  "Mat dung B co canh tu + khong canh tu (thay thung quay)",
                  "Mat cat + chi tiet phong (mat da/inox, den LED, chan tu)"],
        "scales": SCALES["counter"],
        "notes": ["Dim 3 lop: tong - doan - chi tiet", "Cao do: 900 = 750 than + 150 chan tu (theo NTD)",
                  "Ghi chu leader vat lieu theo ma spec, khong ghi mau"],
    },
    "toilet": {
        "vi": "Chi tiet ve sinh",
        "views": ["Mat bang bo tri thiet bi", "Mat bang lat san (huong ron, doc thoat)", "Mat dung 4 huong",
                  "Chi tiet lavabo / vach ngan"],
        "scales": SCALES["toilet"],
        "notes": ["Cao do op gach", "Vi tri thiet bi theo spec", "Doc san ve phieu thu"],
    },
    "furniture": {
        "vi": "Chi tiet do roi",
        "views": ["Mat bang", "Mat dung", "Mat ben", "Chi tiet lien ket / cau tao phong ra cung trang"],
        "scales": SCALES["furniture"],
        "notes": ["Vat lieu khung (vd go tu nhien, sat son tinh dien)",
                  "Boc dem: vd boc da simili, dem mut day 50/40/30 tuy vi tri", "Kich thuoc tong + cao ngoi/mat ban"],
        "proposal": {"seat_height_mm": 450, "bar_stool_seat_mm": 750, "table_height_mm": 750,
                     "bar_table_height_mm": 1050, "cushion_mm": {"seat": 50, "back": 40, "arm": 30}},
    },
    "logo": {
        "vi": "Chi tiet logo",
        "views": ["Mat dung dinh vi tren vach + dim cao do tu san hoan thien (day / dinh logo)",
                  "Chi tiet phong cau tao chu (mat cat chu)"],
        "scales": SCALES["signage"],
        "notes": ["Ghi chu cau tao theo phuong an duoc duyet"],
        "proposal": {
            "options_vi": ["Chu noi khuon vien inox 304 xuoc, mat mica trang sua 3 mm, LED module ben trong",
                           "Chu noi inox 304 xuoc, LED hat chan (halo), cach vach 20-30 mm bang ty ren",
                           "Chu inox guong / inox xuoc khong den, dan keo + vit no"],
            "return_depth_mm": 50, "standoff_mm": 25, "led": "LED module 12V, nguon dat noi de bao tri",
        },
    },
    "artwork": {
        "vi": "Chi tiet treo tranh",
        "views": ["Mat dung dinh vi + dim cao do tam tranh tu san", "Chi tiet khung (mat cat khung)"],
        "scales": SCALES["signage"],
        "notes": ["Khung bao go, tranh in PP, can mang mo (matte), boi format day 5 mm (de xuat)",
                  "Treo bang moc/ray treo tranh"],
        "proposal": {"center_height_mm": 1500, "frame": "go tu nhien 20x40", "print": "in PP can mang mo",
                     "backing": "format (PVC foam) 5 mm"},
    },
}

DETAIL_TYPES["planter"] = {
    "vi": "Chi tiet bon cay",
    "views": ["Mat bang dinh vi bon cay + ma bon cay (khoanh may tren mat bang bo tri)",
              "Mat bang bon cay", "Mat dung", "Mat cat cau tao (bat buoc)", "Anh 3D lien quan (neu co)"],
    "scales": [10, 20, 25, 30],
    "notes": ["Ghi chu tung lop cau tao tu tren xuong, ghi day (mm)", "Cao do mat bon + cao do dat trong"],
    # Proposed build-ups (top to bottom). To be approved by the user before drawing.
    "buildups": {
        "on_grade": {
            "vi": "Bon cay tang tret (tren nen dat)",
            "wall": "Tuong xay gach the 100 hoac 200 (VXM M75), trat 2 mat VXM M75 day 15, mat trong quet chong tham 2 lop",
            "layers": ["Dat trong (gia the) day theo loai cay, mat dat thap hon mieng bon 50",
                       "Vai dia ky thuat (geotextile) ngan dat troi",
                       "Lop thoat nuoc soi 1x2 day 100 (hoac tam thoat nuoc)",
                       "Day bon de ho cho nuoc tham xuong dat, hoac BT lot day 100 co ong thoat",
                       "Mong tuong bon: BT lot M100 day 100 tren nen dat dam chat"],
            "cap": "Mat bon (cap): da / gach op / vua trat, doc 2% ra ngoai",
        },
        "on_slab": {
            "vi": "Bon cay tren lau / tren san BTCT",
            "wall": "Tuong xay gach the 100 hoac 200 (VXM M75) tren san BTCT, trat 2 mat day 15",
            "layers": ["Dat trong (gia the nhe) day theo loai cay",
                       "Vai dia ky thuat (geotextile) chong troi dat",
                       "Lop thoat nuoc: tam thoat nuoc (drainage cell) 20-30 hoac soi nhe day 100",
                       "Lop bao ve chong tham: vua XM day 30-50",
                       "Chong tham 2 lop (mang khoet hoac quet goc xi mang polyme), "
                       "be len thanh bon toi thieu 300 cao hon mat dat, xu ly goc bo bang luoi thuy tinh",
                       "Vua tao doc 1-2% ve phieu thu",
                       "San BTCT hien trang (kiem tra tai trong dat uot truoc khi thi cong)"],
            "drain": "Phieu thu / ong thoat D60-D90 co luoi chan rac, lo xa tran (weep hole)",
            "cap": "Mat bon (cap): da / gach op / vua trat, doc 2% ra ngoai",
            "warnings": ["Tai trong dat uot ~1800-2000 kg/m3: can ket cau kiem tra voi bon lon tren san lau"],
        },
    },
}

TERMS_EN = {
    "FOR TECHNICAL PLANING": "FOR DESIGN DEVELOPMENT",
    "spectification caletory": "specification category",
    "THI CONG": "FOR CONSTRUCTION",
    "TRINH DUYET": "FOR APPROVAL",
    "BAO GIA": "FOR PRICING",
    "HOAN CONG": "AS-BUILT",
}
