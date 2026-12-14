"""Ho so trien khai - AutoCAD side (full AutoCAD through COM).

Every function takes the active COM document (``doc``) and a ``conv`` object that turns
coordinates into COM VARIANT arrays (``ComBackend`` provides it). Tests pass fakes, so this
module is only tested against a fake object model on Linux: verify on the real AutoCAD 2023
before relying on a step. Commands sent with ``SendCommand`` (purge, audit, annotative styles,
scale list) cannot report errors back; their effect is checked by reading the drawing again.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from autocad_mcp import ho_so_trien_khai as hs

AC_MODEL_SPACE = 1
AC_PAPER_SPACE = 0
AC_SELECTION_ALL = 5
LINETYPE_FILE = "acadiso.lin"


class PlainConv:
    """Coordinates as plain tuples (fakes / tests)."""

    @staticmethod
    def pt(x: float, y: float, z: float = 0.0):
        return (float(x), float(y), float(z))

    @staticmethod
    def doubles(values):
        return tuple(float(v) for v in values)


def _items(collection) -> list:
    return [collection.Item(i) for i in range(collection.Count)]


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def _send(doc, command: str) -> None:
    # Only into the target drawing when it is the active tab and AutoCAD is idle,
    # so a typed command never lands in another drawing or inside the user's command.
    from autocad_mcp.backends.com_backend import guarded_send

    guarded_send(doc, command)


# ---------------------------------------------------------------------------
# 1. Survey / Khao sat
# ---------------------------------------------------------------------------


def survey(doc, max_entities: int = 50000) -> dict[str, Any]:
    """Layouts, layers (with entity counts), xrefs, bound-xref layers, block usage, styles."""
    full = _safe(lambda: doc.FullName, "")
    layer_names = [lay.Name for lay in _items(doc.Layers)]
    counts: dict[str, int] = {}
    block_use: dict[str, int] = {}
    scanned = 0
    ms = doc.ModelSpace
    for i in range(min(ms.Count, max_entities)):
        ent = ms.Item(i)
        scanned += 1
        counts[ent.Layer] = counts.get(ent.Layer, 0) + 1
        if ent.ObjectName == "AcDbBlockReference":
            name = _safe(lambda: ent.EffectiveName, None) or _safe(lambda: ent.Name, "?")
            block_use[name] = block_use.get(name, 0) + 1
    xrefs, blocks = [], []
    for blk in _items(doc.Blocks):
        name = blk.Name
        if _safe(lambda: blk.IsXRef, False):
            xrefs.append({"name": name, "path": _safe(lambda: blk.Path, "")})
        elif not name.startswith("*"):
            blocks.append(name)
    layouts = sorted(({"name": lo.Name, "tab_order": _safe(lambda: lo.TabOrder, 0)}
                      for lo in _items(doc.Layouts)), key=lambda d: d["tab_order"])
    classified = hs.classify_layers(layer_names)
    unused_layers = [n for n in layer_names if counts.get(n, 0) == 0]
    return {
        "file": full,
        "forbidden_name": hs.forbidden_path(full),
        "units_insunits": _safe(lambda: doc.GetVariable("INSUNITS")),
        "layouts": layouts,
        "layers": [{"name": n, "entities_model": counts.get(n, 0)} for n in layer_names],
        "unused_layers_in_model": unused_layers,
        "bound_xref_layers": classified["bound_xref_layers"],
        "xrefs": xrefs,
        "blocks_defined": len(blocks),
        "block_usage": dict(sorted(block_use.items(), key=lambda kv: -kv[1])),
        "text_styles": [s.Name for s in _items(doc.TextStyles)],
        "dim_styles": [s.Name for s in _items(doc.DimStyles)],
        "entities_scanned": scanned,
        "features": hs.detect_features(list(block_use) + layer_names),
        "layer_plan": classified["summary"],
    }


# ---------------------------------------------------------------------------
# 2. Cleanup / Don file
# ---------------------------------------------------------------------------


def purge_audit(doc, passes: int = 3) -> dict[str, Any]:
    """PURGE all (several passes: nested items), purge regapps, AUDIT with fix."""
    for _ in range(passes):
        doc.PurgeAll()
    _send(doc, "_.-PURGE _R * _N ")
    _send(doc, "_.AUDIT _Y ")
    return {"purged_passes": passes, "audit": "sent"}


def _all_entities(doc):
    """Every entity in model space, layouts and block definitions (not xrefs)."""
    for blk in _items(doc.Blocks):
        if _safe(lambda: blk.IsXRef, False):
            continue
        for i in range(blk.Count):
            yield blk.Item(i)


def merge_layers(doc, mapping: dict[str, str], delete_old: bool = True) -> dict[str, Any]:
    """Move every entity from each old layer to its target (like LAYMRG), then delete the old layer.

    Done through the object model instead of -LAYMRG so layer names with spaces are safe and
    each failure is reported.
    """
    ensure_layers(doc, {t: hs.STANDARD_LAYERS[t] for t in set(mapping.values()) if t in hs.STANDARD_LAYERS})
    moved: dict[str, int] = {}
    errors = []
    locked = {}
    for name in mapping:
        lay = _safe(lambda: doc.Layers.Item(name))
        if lay is not None and _safe(lambda: lay.Lock, False):
            locked[name] = True
            lay.Lock = False
    for ent in _all_entities(doc):
        tgt = mapping.get(ent.Layer)
        if tgt:
            try:
                src = ent.Layer
                ent.Layer = tgt
                moved[src] = moved.get(src, 0) + 1
            except Exception as exc:  # locked/proxy objects
                errors.append({"layer": ent.Layer, "error": str(exc)})
    deleted = []
    if delete_old:
        for name in mapping:
            try:
                doc.Layers.Item(name).Delete()
                deleted.append(name)
            except Exception as exc:
                errors.append({"layer": name, "error": f"not deleted: {exc}"})
    return {"moved": moved, "deleted": deleted, "unlocked": list(locked), "errors": errors}


# ---------------------------------------------------------------------------
# 3. Standards / Layer, style, ty le
# ---------------------------------------------------------------------------


def ensure_layers(doc, layers: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Create or update layers: color, linetype (loaded if needed), lineweight, plot flag, description."""
    layers = layers or hs.STANDARD_LAYERS
    loaded = {lt.Name.upper() for lt in _items(doc.Linetypes)}
    out = []
    for name, spec in layers.items():
        r = {"layer": name, "ok": True}
        try:
            lay = _safe(lambda: doc.Layers.Item(name)) or doc.Layers.Add(name)
            lay.color = int(spec.get("color", 7))
            lt = spec.get("linetype", "CONTINUOUS").upper()
            if lt not in loaded and lt != "CONTINUOUS":
                try:
                    doc.Linetypes.Load(lt, LINETYPE_FILE)
                    loaded.add(lt)
                except Exception:
                    pass
            if lt in loaded or lt == "CONTINUOUS":
                lay.Linetype = lt
            if spec.get("lineweight") is not None:
                lay.Lineweight = int(round(float(spec["lineweight"]) * 100))
            if "plot" in spec:
                lay.Plottable = bool(spec["plot"])
            lay.Description = spec.get("desc", "")
        except Exception as exc:
            r = {"layer": name, "ok": False, "error": str(exc)}
        out.append(r)
    return out


TEXT_STYLE = "EH-TEXT"
DIM_STYLE = "EH-DIM"
EXTRA_SCALES = (25, 30, 35, 40, 75)


def setup_styles(doc, font_file: str = "arial.ttf", paper_text_mm: float = 2.5) -> dict[str, Any]:
    """Annotative text style + annotative dimension style; scales 1:25-1:75 in the scale list.

    Paper sizes are fixed (2.5 mm text), so dims look the same at every viewport scale.
    """
    _send(doc, f'_.-STYLE {TEXT_STYLE} "{font_file}" _A _Y _N {paper_text_mm} 1 0 _N _N ')
    for var, val in (("DIMTXSTY", TEXT_STYLE), ("DIMTXT", paper_text_mm), ("DIMASZ", 1.5),
                     ("DIMEXO", 1.5), ("DIMEXE", 1.5), ("DIMDLI", 7.0), ("DIMGAP", 0.8),
                     ("DIMTAD", 1), ("DIMTIH", 0), ("DIMTOH", 0), ("DIMDEC", 0), ("DIMZIN", 8),
                     ("DIMBLK", "_ARCHTICK"), ("DIMLUNIT", 2)):
        _safe(lambda: doc.SetVariable(var, val))
    _send(doc, f"_.-DIMSTYLE _AN _Y _S {DIM_STYLE} ")
    for d in EXTRA_SCALES:
        _send(doc, f"_.-SCALELISTEDIT _A 1:{d} 1:{d} _E ")
    return {"text_style": TEXT_STYLE, "dim_style": DIM_STYLE, "scales_added": [f"1:{d}" for d in EXTRA_SCALES],
            "verify": "Kiem tra STYLE/DIMSTYLE co dau annotative (tam giac) trong AutoCAD."}


# ---------------------------------------------------------------------------
# 4. XREF
# ---------------------------------------------------------------------------


def export_base_xref(doc, path: str) -> dict[str, Any]:
    """WBLOCK every model-space object to the base xref file (X-NEN.dwg)."""
    if hs.forbidden_path(path):
        raise ValueError("Ten file co chu 'cu'.")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    doc.ActiveSpace = AC_MODEL_SPACE
    name = "HS_XREF_EXPORT"
    _safe(lambda: doc.SelectionSets.Item(name).Delete())
    ss = doc.SelectionSets.Add(name)
    ss.Select(AC_SELECTION_ALL)
    count = ss.Count
    doc.Wblock(path, ss)
    ss.Delete()
    return {"path": path, "objects": count}


def attach_xref(space, path: str, name: str, conv=PlainConv, x: float = 0.0, y: float = 0.0,
                overlay: bool = True) -> Any:
    """Attach (overlay by default, so nested xrefs never loop) at x, y, scale 1."""
    if hs.forbidden_path(path):
        raise ValueError("Ten file co chu 'cu'.")
    ref = space.AttachExternalReference(path, name, conv.pt(x, y), 1.0, 1.0, 1.0, 0.0, overlay)
    return ref


# ---------------------------------------------------------------------------
# 5. Layouts / Dan trang
# ---------------------------------------------------------------------------

SHEET_INFO_BLOCK = "EH-SHEET-INFO"  # attribute block on each layout: number, title, date, purpose


def create_layout(doc, sheet: dict[str, Any], arrangement: dict[str, Any] | None = None,
                  titleblock_xref: str | None = None, conv=PlainConv, media: str | None = None,
                  info: dict[str, str] | None = None) -> dict[str, Any]:
    """One layout per sheet: title block xref, sheet-info block, scaled locked viewports, view titles."""
    name = sheet.get("layout_name") or hs.layout_name(sheet)
    lo = _safe(lambda: doc.Layouts.Item(name)) or doc.Layouts.Add(name)
    spec = hs.SHEETS[(arrangement or {}).get("sheet", "A3")]
    _safe(lambda: setattr(lo, "CanonicalMediaName", media or spec["media"]))
    _safe(lambda: setattr(lo, "PaperUnits", 1))  # millimeters
    _safe(lambda: setattr(lo, "TabOrder", int(sheet.get("order", 1))))
    space = lo.Block
    hs_layers = {k: hs.STANDARD_LAYERS[k] for k in ("G-ANNO-NPLT", "G-ANNO-TTLB", "A-ANNO-TEXT")}
    ensure_layers(doc, hs_layers)
    result: dict[str, Any] = {"layout": name, "viewports": [], "errors": []}
    if titleblock_xref:
        try:
            tb = attach_xref(space, titleblock_xref, "X-KHUNG-TEN", conv)
            tb.Layer = "G-ANNO-TTLB"
            result["titleblock"] = tb.Handle
        except Exception as exc:
            result["errors"].append({"titleblock": str(exc)})
    values = {"SO_BV": sheet["number"], "TEN_BV": sheet["title"], **(info or {})}
    if _safe(lambda: doc.Blocks.Item(SHEET_INFO_BLOCK)) is None:
        result["errors"].append({"sheet_info": f"Chua co block {SHEET_INFO_BLOCK} (so/ten trang) trong file: "
                                               "tao block nay hoac dung field Sheet Set trong khung ten."})
    else:
        try:
            blk = space.InsertBlock(conv.pt(0, 0), SHEET_INFO_BLOCK, 1.0, 1.0, 1.0, 0.0)
            blk.Layer = "G-ANNO-TTLB"
            for att in blk.GetAttributes():
                if att.TagString in values:
                    att.TextString = values[att.TagString]
            result["sheet_info"] = blk.Handle
        except Exception as exc:
            result["errors"].append({"sheet_info": str(exc)})
    for vp_spec in (arrangement or {}).get("viewports", []):
        try:
            cx, cy = vp_spec["paper_center"]
            w, h = vp_spec["paper_size"]
            vp = space.AddPViewport(conv.pt(cx, cy), w, h)
            vp.Layer = "G-ANNO-NPLT"
            vp.ViewportOn = True
            mcx, mcy = vp_spec["model_center"]
            _safe(lambda: setattr(vp, "Target", conv.pt(mcx, mcy)))
            vp.CustomScale = 1.0 / float(vp_spec["scale"])
            _set_annotation_scale(doc, vp, vp_spec["scale"], conv, mcx, mcy)
            if vp_spec.get("screen_layers"):
                result.setdefault("screened", []).append(
                    screen_layers(doc, vp, vp_spec["screen_layers"], hs.SCREEN_TRANSPARENCY))
            vp.DisplayLocked = True
            tx, ty = vp_spec["title_at"]
            t = space.AddText(vp_spec["title"], conv.pt(tx, ty), 3.5)
            t.Layer = "A-ANNO-TEXT"
            s = space.AddText(vp_spec["scale_text"], conv.pt(tx, ty - 5.0), 2.5)
            s.Layer = "A-ANNO-TEXT"
            result["viewports"].append({"name": vp_spec["name"], "handle": vp.Handle, "scale": vp_spec["scale"]})
        except Exception as exc:
            result["errors"].append({"viewport": vp_spec.get("name"), "error": str(exc)})
    return result


def screen_layers(doc, vp, layers: list[str], transparency: int = 70) -> dict[str, Any]:
    """Viewport layer override: plot the given layers faded (e.g. ceiling under lighting plan).

    Uses -VPLAYER TRansparency on the current viewport and turns on plot transparency.
    """
    try:
        doc.ActiveSpace = AC_PAPER_SPACE
        doc.MSpace = True
        doc.ActivePViewport = vp
        _send(doc, f"_.-VPLAYER _TR {int(transparency)} {','.join(layers)} _C  ")
    finally:
        _safe(lambda: setattr(doc, "MSpace", False))
    _safe(lambda: doc.SetVariable("PLOTTRANSPARENCYOVERRIDE", 2))
    return {"viewport": vp.Handle, "layers": layers, "transparency": transparency,
            "verify": "Kiem tra trong Layer Properties cot VP Transparency va tick 'Plot transparency' khi in."}


def _set_annotation_scale(doc, vp, denominator: int, conv, mcx: float, mcy: float) -> None:
    """Center the model view in the viewport and set its annotation scale (CANNOSCALE in MSPACE)."""
    try:
        doc.ActiveSpace = AC_PAPER_SPACE
        doc.MSpace = True
        doc.ActivePViewport = vp
        app = doc.Application
        app.ZoomCenter(conv.pt(mcx, mcy), 1.0)
        vp.CustomScale = 1.0 / float(denominator)
        doc.SetVariable("CANNOSCALE", f"1:{denominator}")
    except Exception:
        pass
    finally:
        _safe(lambda: setattr(doc, "MSpace", False))


# ---------------------------------------------------------------------------
# 6. Sheet set / Danh muc
# ---------------------------------------------------------------------------


def create_sheet_set(dst_path: str, register: dict[str, Any], dwg_path: str,
                     set_name: str = "HSKT", progid: str = "AcSmComponents.AcSmSheetSetMgr") -> dict[str, Any]:
    """Create a .dst sheet set with one subset per discipline and import the layouts as sheets.

    Uses the Sheet Set Manager COM API (AcSmComponents). Sheet number and title are set from
    the register, so title block fields %<\\AcSm Sheet.Number>% / Sheet.Title read them.
    """
    import win32com.client  # Windows only

    mgr = win32com.client.Dispatch(progid)
    db = mgr.CreateDatabase(dst_path, "", True)
    db.LockDb(db)
    imported, errors = [], []
    try:
        ss = db.GetSheetSet()
        ss.SetName(set_name)
        subsets: dict[str, Any] = {}
        for sh in register["sheets"]:
            if sh.get("kind") == "cover":
                continue
            try:
                prefix = sh["prefix"]
                if prefix not in subsets:
                    title = next((d["vi"] for d in hs.DISCIPLINES if d["prefix"] == prefix), prefix)
                    subsets[prefix] = ss.CreateSubset(title, prefix, "", "", "", False)
                ref = win32com.client.Dispatch("AcSmComponents.AcSmAcDbLayoutReference")
                ref.InitNew(db)
                ref.SetFileName(dwg_path)
                ref.SetName(sh["layout_name"])
                sheet = subsets[prefix].ImportSheet(ref)
                subsets[prefix].InsertComponent(sheet, None)
                sheet.SetNumber(sh["number"])
                sheet.SetTitle(sh["title"])
                imported.append(sh["number"])
            except Exception as exc:
                errors.append({"sheet": sh.get("number"), "error": str(exc)})
    finally:
        db.UnlockDb(db, True)
    return {"dst": dst_path, "imported": imported, "errors": errors,
            "fields": {"number": "%<\\AcSm Sheet.Number>%", "title": "%<\\AcSm Sheet.Title>%"}}


def sheet_list_table(space, register: dict[str, Any], conv=PlainConv, x: float = 30.0, y: float = 280.0,
                     row_h: float = 6.0, widths: tuple[float, float] = (25.0, 120.0)) -> dict[str, Any]:
    """Drawing index as an AutoCAD table: SO BAN VE | TEN BAN VE (covers shown as '--')."""
    rows = [sh for sh in register["sheets"] if sh.get("kind") != "index"]
    tbl = space.AddTable(conv.pt(x, y), len(rows) + 2, 2, row_h, widths[1])
    tbl.SetColumnWidth(0, widths[0])
    tbl.SetText(0, 0, "DANH MUC BAN VE")
    tbl.SetText(1, 0, "SO BAN VE")
    tbl.SetText(1, 1, "TEN BAN VE")
    for i, sh in enumerate(rows, start=2):
        tbl.SetText(i, 0, sh["number"])
        tbl.SetText(i, 1, sh["title"])
    _safe(lambda: setattr(tbl, "Layer", "A-ANNO-TEXT"))
    return {"handle": tbl.Handle, "rows": len(rows)}


# ---------------------------------------------------------------------------
# 7. Callouts and references / Callout chi tiet
# ---------------------------------------------------------------------------


def callout(doc, rect: list[float], label: str, key: str, register: dict[str, Any], conv=PlainConv,
            text_height: float = 250.0) -> dict[str, Any]:
    """Frame the detail area in model space and write 'LABEL / XEM TRANG <no>' next to it.

    The handles are stored in register['references'] so ``refresh_references`` rewrites the
    sheet number after any renumbering.
    """
    ensure_layers(doc, {"A-ANNO-SYMB": hs.STANDARD_LAYERS["A-ANNO-SYMB"]})
    x0, y0, x1, y1 = rect
    ms = doc.ModelSpace
    frame = ms.AddLightWeightPolyline(conv.doubles([x0, y0, x1, y0, x1, y1, x0, y1]))
    frame.Closed = True
    frame.Layer = "A-ANNO-SYMB"
    _safe(lambda: setattr(frame, "Linetype", "DASHED"))
    text = hs.reference_text(label, register, key)
    mt = ms.AddMText(conv.pt(x1 + text_height, y1), text_height * 12, text)
    mt.Height = text_height
    mt.Layer = "A-ANNO-SYMB"
    ref = {"frame": frame.Handle, "text": mt.Handle, "label": label, "key": key}
    register.setdefault("references", []).append(ref)
    missing = hs.find_sheet(register, key) is None
    return {**ref, "text_value": text, **({"warning": f"Chua co trang voi khoa '{key}'"} if missing else {})}


def refresh_references(doc, register: dict[str, Any]) -> dict[str, Any]:
    """Rewrite every callout text from the register (run after renumbering sheets)."""
    updated, missing = [], []
    for ref in register.get("references", []):
        try:
            mt = doc.HandleToObject(ref["text"])
            mt.TextString = hs.reference_text(ref["label"], register, ref["key"])
            updated.append(ref["text"])
        except Exception:
            missing.append(ref["text"])
    return {"updated": updated, "missing_handles": missing}


# ---------------------------------------------------------------------------
# 8. Spec table, tags / Bang vat lieu, ma
# ---------------------------------------------------------------------------


def table_from_rows(space, rows: list[list[str]], conv=PlainConv, x: float = 0.0, y: float = 0.0,
                    row_h: float = 6.0, col_w: float = 40.0, title: str | None = None) -> dict[str, Any]:
    n_rows = len(rows) + (1 if title else 0)
    n_cols = max(len(r) for r in rows) if rows else 1
    tbl = space.AddTable(conv.pt(x, y), n_rows, n_cols, row_h, col_w)
    off = 0
    if title:
        tbl.SetText(0, 0, title)
        off = 1
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            tbl.SetText(i + off, j, str(v))
    _safe(lambda: setattr(tbl, "Layer", "A-ANNO-TEXT"))
    return {"handle": tbl.Handle, "rows": n_rows, "cols": n_cols}


def update_table(doc, handle: str, rows: list[list[str]], title_rows: int = 1) -> dict[str, Any]:
    """Refresh a spec table after the Excel file changed (rows added at the end if needed)."""
    tbl = doc.HandleToObject(handle)
    need = len(rows) + title_rows
    if tbl.Rows < need:
        tbl.InsertRows(tbl.Rows, tbl.GetRowHeight(tbl.Rows - 1), need - tbl.Rows)
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            tbl.SetText(i + title_rows, j, str(v))
    return {"handle": handle, "rows": need}


def draw_texts(doc, prims: list[dict[str, Any]], conv=PlainConv) -> list[str]:
    """Plain text primitives (H= tags, furniture codes) into model space."""
    layers = {p["layer"] for p in prims if p.get("layer") in hs.STANDARD_LAYERS}
    ensure_layers(doc, {k: hs.STANDARD_LAYERS[k] for k in layers})
    handles = []
    ms = doc.ModelSpace
    for p in prims:
        t = ms.AddText(p["text"], conv.pt(*p["insert"]), p["height"])
        if p.get("layer"):
            t.Layer = p["layer"]
        handles.append(t.Handle)
    return handles


def block_instances(doc, layer_filter: str | None = None) -> list[dict[str, Any]]:
    """Placed blocks in model space (definition name + insertion point) for item coding."""
    out = []
    ms = doc.ModelSpace
    for i in range(ms.Count):
        ent = ms.Item(i)
        if ent.ObjectName != "AcDbBlockReference":
            continue
        if layer_filter and ent.Layer != layer_filter:
            continue
        name = _safe(lambda: ent.EffectiveName, None) or ent.Name
        p = ent.InsertionPoint
        out.append({"definition": name, "x": float(p[0]), "y": float(p[1]), "handle": ent.Handle,
                    "layer": ent.Layer})
    return out
