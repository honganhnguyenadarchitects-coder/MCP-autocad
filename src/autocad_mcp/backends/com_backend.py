"""COM (ActiveX) backend for full AutoCAD on Windows.

Drives a running AutoCAD (not LT) through its ActiveX/COM automation API via pywin32.
AutoCAD LT has no COM automation, so LT users stay on the File IPC backend.

All angles in this API are in degrees (like the other backends); they are converted
to radians before they reach AutoCAD.
"""

from __future__ import annotations

import math
import os
import time
from typing import Any

import structlog

from autocad_mcp.backends.base import AutoCADBackend, BackendCapabilities, CommandResult

log = structlog.get_logger()

PROG_IDS = ("AutoCAD.Application",)
# AcSaveAsType: ac2013_dxf
AC2013_DXF = 61
# COM errors AutoCAD returns while it is busy (modal dialog, running command)
_BUSY_HRESULTS = (-2147418111, -2147417846)  # RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER
# How long to keep retrying while AutoCAD is busy (a dialog open, the user mid-command).
BUSY_WAIT_S = float(os.environ.get("AUTOCAD_MCP_COM_BUSY_WAIT", "30"))

BUSY_MSG = (
    "AutoCAD dang ban qua {s:.0f} giay (co hop thoai dang mo hoac lenh dang chay). "
    "Dong hop thoai / bam Esc trong AutoCAD roi chay lai. / AutoCAD stayed busy for {s:.0f}s "
    "(a dialog is open or a command is running)."
)
NOT_ACTIVE_MSG = (
    "Lenh go (LISP/undo/redo) chi chay duoc khi ban ve dich '{name}' la tab dang mo trong AutoCAD. "
    "Cac thao tac ve thuong van chay ngam. Bam lai tab '{name}' roi chay lai; khong tu doi tab cua ban. "
    "/ Typed commands need the target drawing '{name}' to be the active tab in AutoCAD."
)
NOT_QUIESCENT_MSG = (
    "AutoCAD dang chay mot lenh (co the ban dang go lenh) qua {s:.0f} giay; khong chen lenh vao giua. "
    "Bam Esc hoac lam xong lenh roi chay lai. / AutoCAD is in the middle of a command; not interleaving."
)
TARGET_CLOSED_MSG = (
    "Ban ve dich da bi dong. Dung drawing open {{path}} (hoac drawing target) de chon lai; "
    "MCP khong tu ve sang ban ve khac. / The target drawing was closed; choose it again."
)


def _norm_path(path: str | None) -> str:
    return (path or "").replace("\\", "/").strip().lower()


def same_document(a, b) -> bool:
    """True when two AcadDocument references are the same drawing."""
    if a is b:
        return True
    try:
        full_a, full_b = _norm_path(a.FullName), _norm_path(b.FullName)
        if full_a or full_b:
            return full_a == full_b
        return a.Name == b.Name  # unsaved drawings have no FullName
    except Exception:
        return False


def _hresult(exc) -> int | None:
    hresult = getattr(exc, "hresult", None)
    if hresult is None and getattr(exc, "args", None):
        hresult = exc.args[0]
    return hresult


def wait_quiescent(app, wait: float | None = None, delay: float = 0.25) -> None:
    """Wait until AutoCAD is idle at the command prompt, so typed input never lands
    inside a command the user is running. No-op when the app cannot report its state."""
    if app is None:
        return
    wait = BUSY_WAIT_S if wait is None else wait
    deadline = time.monotonic() + wait
    while True:
        try:
            quiescent = bool(app.GetAcadState().IsQuiescent)
        except Exception as exc:
            if _hresult(exc) in _BUSY_HRESULTS:
                quiescent = False
            else:
                return  # older AutoCAD without GetAcadState: best effort
        if quiescent:
            return
        if time.monotonic() >= deadline:
            raise RuntimeError(NOT_QUIESCENT_MSG.format(s=wait))
        time.sleep(delay)


def guarded_send(doc, text: str, app=None, wait: float | None = None) -> None:
    """SendCommand to ``doc`` without switching the user's tab or interrupting their command.

    AutoCAD's SendCommand acts on the active drawing (and may activate ``doc`` itself),
    so it is refused unless ``doc`` is already the active tab, then sent only when idle.
    """
    app = app if app is not None else getattr(doc, "Application", None)
    if app is not None:
        try:
            active = app.ActiveDocument
        except Exception:
            active = None
        if active is not None and not same_document(active, doc):
            raise RuntimeError(NOT_ACTIVE_MSG.format(name=getattr(doc, "Name", "?")))
        wait_quiescent(app, wait)
    doc.SendCommand(text if text.endswith("\n") else text + "\n")

_COLOR_MAP = {
    "red": 1, "yellow": 2, "green": 3, "cyan": 4,
    "blue": 5, "magenta": 6, "white": 7, "grey": 8, "gray": 8,
}


def color_to_int(color: str | int | None) -> int:
    if color is None:
        return 7
    if isinstance(color, int):
        return color
    text = str(color).strip().lower()
    if text.isdigit():
        return int(text)
    return _COLOR_MAP.get(text, 7)


def get_autocad_app(launch: bool = False):
    """Return the AutoCAD.Application COM object, or None when unavailable.

    With launch=True a new AutoCAD instance is started when none is running.
    """
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        return None
    pythoncom.CoInitialize()
    for prog_id in PROG_IDS:
        try:
            return win32com.client.GetActiveObject(prog_id)
        except Exception:
            pass
    if launch:
        for prog_id in PROG_IDS:
            try:
                app = win32com.client.Dispatch(prog_id)
                app.Visible = True
                return app
            except Exception as exc:
                log.info("autocad_com_launch_failed", prog_id=prog_id, error=str(exc))
    return None


class ComBackend(AutoCADBackend):
    """Full AutoCAD automation through COM (pywin32)."""

    def __init__(self, app=None, launch: bool = False):
        self._app = app
        self._launch = launch
        self._screenshot = None
        # The drawing MCP works on. Pinned once (first use, drawing open/create/target) and
        # never silently swapped for whatever tab the user clicks, so the user can keep
        # working in other drawings or other programs while MCP draws.
        self._target = None

    # ------------------------------------------------------------------ basics

    @property
    def name(self) -> str:
        return "com"

    @property
    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            can_read_drawing=True,
            can_modify_entities=True,
            can_create_entities=True,
            can_screenshot=True,
            can_save=True,
            can_plot_pdf=True,
            can_zoom=True,
            can_query_entities=True,
            can_file_operations=True,
            can_undo=True,
        )

    async def initialize(self) -> CommandResult:
        if self._app is None:
            self._app = get_autocad_app(launch=self._launch)
        if self._app is None:
            return CommandResult(
                ok=False,
                error="Khong ket noi duoc AutoCAD qua COM. Hay mo AutoCAD (ban day du, khong phai LT) "
                      "va mo mot ban ve. / AutoCAD COM not available: start full AutoCAD and open a drawing.",
            )
        try:
            if self._app.Documents.Count == 0:
                self._app.Documents.Add()
        except Exception as exc:
            return CommandResult(ok=False, error=f"AutoCAD COM error: {exc}")
        return CommandResult(ok=True, payload={"backend": "com", "version": self._call(lambda: self._app.Version)})

    async def status(self) -> CommandResult:
        try:
            doc = self._doc
            return CommandResult(ok=True, payload={
                "backend": "com",
                "autocad_version": self._call(lambda: self._app.Version),
                "drawing": self._call(lambda: doc.Name),
                "path": self._call(lambda: doc.FullName),
                "entity_count": self._call(lambda: doc.ModelSpace.Count),
                "target_is_active_tab": self._is_active(doc),
                "capabilities": dict(self.capabilities.__dict__),
            })
        except Exception as exc:
            return CommandResult(ok=False, error=str(exc))

    # ----------------------------------------------------------------- helpers

    @staticmethod
    def _call(fn, wait: float | None = None, delay: float = 0.25):
        """Run a COM call, retrying while AutoCAD reports it is busy (dialog, running command).

        COM calls need no focus: they keep working while AutoCAD is minimised or another
        program is in front. Gives up after ``wait`` seconds with a readable message.
        """
        wait = BUSY_WAIT_S if wait is None else wait
        deadline = time.monotonic() + wait
        while True:
            try:
                return fn()
            except Exception as exc:  # pywintypes.com_error
                if _hresult(exc) not in _BUSY_HRESULTS:
                    raise
                if time.monotonic() >= deadline:
                    raise RuntimeError(BUSY_MSG.format(s=wait)) from exc
                time.sleep(delay)

    @property
    def _doc(self):
        """The pinned target drawing (not simply whichever tab is active right now)."""
        if self._target is None:
            self._target = self._call(lambda: self._app.ActiveDocument)
            return self._target
        target = self._target
        try:
            self._call(lambda: target.Name)
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(TARGET_CLOSED_MSG) from exc
        return target

    def _is_active(self, doc=None) -> bool:
        doc = doc if doc is not None else self._doc
        try:
            return same_document(self._call(lambda: self._app.ActiveDocument), doc)
        except Exception:
            return False

    def _send_command(self, text: str) -> None:
        doc = self._doc
        self._call(lambda: guarded_send(doc, text, app=self._app))

    def _find_open(self, path: str):
        docs = self._app.Documents
        want = _norm_path(path)
        for i in range(self._call(lambda: docs.Count)):
            doc = self._call(lambda i=i: docs.Item(i))
            if _norm_path(self._call(lambda: doc.FullName)) == want:
                return doc
        return None

    def _target_payload(self, doc, **extra) -> dict:
        payload = {
            "target": self._call(lambda: doc.Name),
            "path": self._call(lambda: doc.FullName),
            "target_is_active_tab": self._is_active(doc),
        }
        try:
            payload["read_only"] = bool(self._call(lambda: doc.ReadOnly))
        except Exception:
            pass
        payload.update(extra)
        return payload

    @property
    def _ms(self):
        return self._call(lambda: self._doc.ModelSpace)

    @staticmethod
    def _pt(x: float, y: float, z: float = 0.0):
        import pythoncom
        import win32com.client
        return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, (float(x), float(y), float(z)))

    @staticmethod
    def _doubles(values):
        import pythoncom
        import win32com.client
        return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, tuple(float(v) for v in values))

    @staticmethod
    def _objects(objs):
        import pythoncom
        import win32com.client
        return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, tuple(objs))

    def _ensure_layer(self, layer: str | None):
        if not layer:
            return
        layers = self._doc.Layers
        try:
            layers.Item(layer)
        except Exception:
            self._call(lambda: layers.Add(layer))

    def _finish(self, ent, entity_type: str, layer: str | None = None) -> CommandResult:
        if layer:
            self._ensure_layer(layer)
            self._call(lambda: setattr(ent, "Layer", layer))
        return CommandResult(ok=True, payload={"entity_type": entity_type, "handle": ent.Handle})

    def _obj(self, entity_id: str):
        if entity_id == "last":
            ms = self._ms
            count = ms.Count
            if count == 0:
                raise RuntimeError("Drawing is empty")
            return ms.Item(count - 1)
        return self._call(lambda: self._doc.HandleToObject(entity_id))

    def _wrap(self, fn) -> CommandResult:
        try:
            return fn()
        except Exception as exc:
            return CommandResult(ok=False, error=str(exc))

    # --------------------------------------------------------------- drawing

    async def drawing_info(self) -> CommandResult:
        def run():
            doc = self._doc
            layers = [doc.Layers.Item(i).Name for i in range(doc.Layers.Count)]
            blocks = []
            for i in range(doc.Blocks.Count):
                b = doc.Blocks.Item(i)
                if not b.Name.startswith("*") and not b.IsLayout and not b.IsXRef:
                    blocks.append(b.Name)
            payload = {
                "name": doc.Name,
                "path": doc.FullName,
                "entity_count": doc.ModelSpace.Count,
                "layers": layers,
                "blocks": blocks,
                "current_layer": doc.ActiveLayer.Name,
            }
            try:
                payload["extents"] = {
                    "min": list(doc.GetVariable("EXTMIN"))[:2],
                    "max": list(doc.GetVariable("EXTMAX"))[:2],
                }
            except Exception:
                pass
            return CommandResult(ok=True, payload=payload)
        return self._wrap(run)

    async def drawing_save(self, path: str | None = None) -> CommandResult:
        def run():
            doc = self._doc
            if path:
                self._call(lambda: doc.SaveAs(path))
            else:
                self._call(lambda: doc.Save())
            return CommandResult(ok=True, payload={"path": doc.FullName})
        return self._wrap(run)

    async def drawing_save_as_dxf(self, path: str) -> CommandResult:
        def run():
            # SaveAs renames the active document; keep working on the DWG afterwards.
            doc = self._doc
            self._call(lambda: doc.SaveAs(path, AC2013_DXF))
            return CommandResult(ok=True, payload={"path": path, "note": "Ban ve dang mo da doi sang file DXF nay."})
        return self._wrap(run)

    async def drawing_create(self, name: str | None = None) -> CommandResult:
        def run():
            doc = self._call(lambda: self._app.Documents.Add())
            self._target = doc
            self._call(lambda: doc.Activate())
            return CommandResult(ok=True, payload={"name": doc.Name, **self._target_payload(doc)})
        return self._wrap(run)

    async def drawing_open(self, path: str, activate: bool = True) -> CommandResult:
        """Open ``path`` (or reuse it when already open) and make it the drawing MCP draws in.

        ``activate`` only switches AutoCAD's own drawing tab so the user can watch; it never
        brings AutoCAD in front of other programs. Later drawing calls target this document
        even if the user clicks another tab.
        """
        def run():
            doc = self._find_open(path)
            reused = doc is not None
            if doc is None:
                if not os.path.exists(path):
                    raise FileNotFoundError(f"Khong thay file / File not found: {path}")
                doc = self._call(lambda: self._app.Documents.Open(path))
            self._target = doc
            if activate:
                self._call(lambda: doc.Activate())
            payload = self._target_payload(doc, reused_open_drawing=reused)
            if payload.get("read_only"):
                payload["warning"] = ("File dang mo chi doc (co the nguoi/may khac dang mo). Ve duoc nhung "
                                      "khong luu de len file goc. / Opened read-only.")
            return CommandResult(ok=True, payload=payload)
        return self._wrap(run)

    async def drawing_target(self) -> CommandResult:
        """Pin the drawing that is the active AutoCAD tab right now as MCP's target."""
        def run():
            doc = self._call(lambda: self._app.ActiveDocument)
            self._target = doc
            return CommandResult(ok=True, payload=self._target_payload(doc))
        return self._wrap(run)

    async def drawing_purge(self) -> CommandResult:
        def run():
            self._call(lambda: self._doc.PurgeAll())
            return CommandResult(ok=True, payload={"purged": True})
        return self._wrap(run)

    async def drawing_plot_pdf(self, path: str) -> CommandResult:
        def run():
            doc = self._doc
            layout = doc.ActiveLayout
            self._call(lambda: setattr(layout, "ConfigName", "DWG To PDF.pc3"))
            self._call(lambda: doc.SetVariable("BACKGROUNDPLOT", 0))
            ok = self._call(lambda: doc.Plot.PlotToFile(path))
            return CommandResult(ok=bool(ok), payload={"path": path}, error=None if ok else "PlotToFile failed")
        return self._wrap(run)

    async def drawing_get_variables(self, names: list[str] | None = None) -> CommandResult:
        def run():
            doc = self._doc
            result: dict[str, Any] = {}
            for name in names or ["DWGNAME", "DWGPREFIX", "CLAYER", "INSUNITS", "DIMSCALE", "LTSCALE"]:
                try:
                    value = doc.GetVariable(name)
                    result[name] = list(value) if isinstance(value, tuple) else value
                except Exception:
                    result[name] = None
            return CommandResult(ok=True, payload=result)
        return self._wrap(run)

    async def set_variable(self, name: str, value) -> CommandResult:
        def run():
            self._call(lambda: self._doc.SetVariable(name, value))
            return CommandResult(ok=True, payload={name: value})
        return self._wrap(run)

    async def set_dimension_scale(self, scale: float) -> CommandResult:
        return await self.set_variable("DIMSCALE", float(scale))

    async def undo(self) -> CommandResult:
        return await self.execute_lisp('(command "_.U")')

    async def redo(self) -> CommandResult:
        return await self.execute_lisp('(command "_.REDO")')

    async def execute_lisp(self, code: str) -> CommandResult:
        def run():
            self._send_command(code.strip() + "\n")
            return CommandResult(ok=True, payload={"sent": True, "note": "SendCommand khong tra ve gia tri LISP."})
        return self._wrap(run)

    # -------------------------------------------------------------- entities

    async def create_line(self, x1, y1, x2, y2, layer=None) -> CommandResult:
        return self._wrap(lambda: self._finish(
            self._call(lambda: self._ms.AddLine(self._pt(x1, y1), self._pt(x2, y2))), "LINE", layer))

    async def create_circle(self, cx, cy, radius, layer=None) -> CommandResult:
        return self._wrap(lambda: self._finish(
            self._call(lambda: self._ms.AddCircle(self._pt(cx, cy), float(radius))), "CIRCLE", layer))

    async def create_polyline(self, points, closed=False, layer=None) -> CommandResult:
        def run():
            if len(points) < 2:
                raise ValueError("Polyline needs at least 2 points")
            flat = [c for p in points for c in (p[0], p[1])]
            ent = self._call(lambda: self._ms.AddLightWeightPolyline(self._doubles(flat)))
            if closed:
                self._call(lambda: setattr(ent, "Closed", True))
            return self._finish(ent, "LWPOLYLINE", layer)
        return self._wrap(run)

    async def create_rectangle(self, x1, y1, x2, y2, layer=None) -> CommandResult:
        return await self.create_polyline([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], True, layer)

    async def create_arc(self, cx, cy, radius, start_angle, end_angle, layer=None) -> CommandResult:
        return self._wrap(lambda: self._finish(self._call(lambda: self._ms.AddArc(
            self._pt(cx, cy), float(radius), math.radians(start_angle), math.radians(end_angle))), "ARC", layer))

    async def create_ellipse(self, cx, cy, major_x, major_y, ratio, layer=None) -> CommandResult:
        return self._wrap(lambda: self._finish(self._call(lambda: self._ms.AddEllipse(
            self._pt(cx, cy), self._pt(major_x - cx, major_y - cy), float(ratio))), "ELLIPSE", layer))

    async def create_mtext(self, x, y, width, text, height=2.5, layer=None) -> CommandResult:
        def run():
            ent = self._call(lambda: self._ms.AddMText(self._pt(x, y), float(width), text))
            self._call(lambda: setattr(ent, "Height", float(height)))
            return self._finish(ent, "MTEXT", layer)
        return self._wrap(run)

    async def create_hatch(self, entity_id, pattern="ANSI31", scale=1.0, angle=0.0) -> CommandResult:
        def run():
            boundary = self._obj(entity_id)
            pattern_type = 1  # acHatchPatternTypePreDefined
            hatch = self._call(lambda: self._ms.AddHatch(pattern_type, pattern.upper(), True))
            if pattern.upper() != "SOLID":
                self._call(lambda: setattr(hatch, "PatternScale", float(scale)))
                self._call(lambda: setattr(hatch, "PatternAngle", math.radians(angle)))
            self._call(lambda: hatch.AppendOuterLoop(self._objects([boundary])))
            self._call(lambda: hatch.Evaluate())
            return self._finish(hatch, "HATCH", boundary.Layer)
        return self._wrap(run)

    async def entity_list(self, layer=None) -> CommandResult:
        def run():
            ms = self._ms
            entities = []
            for i in range(ms.Count):
                e = ms.Item(i)
                if layer and e.Layer != layer:
                    continue
                entities.append({"type": e.ObjectName, "handle": e.Handle, "layer": e.Layer})
            return CommandResult(ok=True, payload={"entities": entities, "count": len(entities)})
        return self._wrap(run)

    async def entity_count(self, layer=None) -> CommandResult:
        def run():
            ms = self._ms
            if not layer:
                return CommandResult(ok=True, payload={"count": ms.Count})
            count = sum(1 for i in range(ms.Count) if ms.Item(i).Layer == layer)
            return CommandResult(ok=True, payload={"count": count})
        return self._wrap(run)

    async def entity_get(self, entity_id) -> CommandResult:
        def run():
            e = self._obj(entity_id)
            info: dict[str, Any] = {"type": e.ObjectName, "handle": e.Handle, "layer": e.Layer}
            for prop, key in (("StartPoint", "start"), ("EndPoint", "end"), ("Center", "center"),
                              ("Radius", "radius"), ("TextString", "text"), ("Area", "area"),
                              ("Length", "length"), ("InsertionPoint", "insert"), ("Coordinates", "coordinates")):
                try:
                    value = getattr(e, prop)
                    info[key] = list(value) if isinstance(value, tuple) else value
                except Exception:
                    pass
            return CommandResult(ok=True, payload=info)
        return self._wrap(run)

    async def entity_erase(self, entity_id) -> CommandResult:
        def run():
            self._call(lambda: self._obj(entity_id).Delete())
            return CommandResult(ok=True, payload={"erased": entity_id})
        return self._wrap(run)

    async def entity_copy(self, entity_id, dx, dy) -> CommandResult:
        def run():
            copy = self._call(lambda: self._obj(entity_id).Copy())
            self._call(lambda: copy.Move(self._pt(0, 0), self._pt(dx, dy)))
            return CommandResult(ok=True, payload={"handle": copy.Handle})
        return self._wrap(run)

    async def entity_move(self, entity_id, dx, dy) -> CommandResult:
        def run():
            self._call(lambda: self._obj(entity_id).Move(self._pt(0, 0), self._pt(dx, dy)))
            return CommandResult(ok=True, payload={"moved": entity_id})
        return self._wrap(run)

    async def entity_rotate(self, entity_id, cx, cy, angle) -> CommandResult:
        def run():
            self._call(lambda: self._obj(entity_id).Rotate(self._pt(cx, cy), math.radians(angle)))
            return CommandResult(ok=True, payload={"rotated": entity_id})
        return self._wrap(run)

    async def entity_scale(self, entity_id, cx, cy, factor) -> CommandResult:
        def run():
            self._call(lambda: self._obj(entity_id).ScaleEntity(self._pt(cx, cy), float(factor)))
            return CommandResult(ok=True, payload={"scaled": entity_id})
        return self._wrap(run)

    async def entity_mirror(self, entity_id, x1, y1, x2, y2) -> CommandResult:
        def run():
            copy = self._call(lambda: self._obj(entity_id).Mirror(self._pt(x1, y1), self._pt(x2, y2)))
            return CommandResult(ok=True, payload={"handle": copy.Handle})
        return self._wrap(run)

    async def entity_offset(self, entity_id, distance) -> CommandResult:
        def run():
            result = self._call(lambda: self._obj(entity_id).Offset(float(distance)))
            return CommandResult(ok=True, payload={"handles": [e.Handle for e in result]})
        return self._wrap(run)

    async def entity_array(self, entity_id, rows, cols, row_dist, col_dist) -> CommandResult:
        def run():
            result = self._call(lambda: self._obj(entity_id).ArrayRectangular(
                int(rows), int(cols), 1, float(row_dist), float(col_dist), 0.0))
            handles = [e.Handle for e in result]
            return CommandResult(ok=True, payload={"copies": len(handles), "handles": handles})
        return self._wrap(run)

    # ----------------------------------------------------------------- layers

    async def layer_list(self) -> CommandResult:
        def run():
            layers = []
            coll = self._doc.Layers
            for i in range(coll.Count):
                lay = coll.Item(i)
                layers.append({
                    "name": lay.Name, "color": lay.color, "linetype": lay.Linetype,
                    "is_frozen": lay.Freeze, "is_locked": lay.Lock, "is_on": lay.LayerOn,
                })
            return CommandResult(ok=True, payload={"layers": layers})
        return self._wrap(run)

    def _load_linetype(self, linetype: str):
        if not linetype or linetype.upper() in ("CONTINUOUS", "BYLAYER", "BYBLOCK"):
            return
        doc = self._doc
        try:
            doc.Linetypes.Item(linetype)
            return
        except Exception:
            pass
        for lin_file in ("acadiso.lin", "acad.lin"):
            try:
                self._call(lambda: doc.Linetypes.Load(linetype, lin_file))
                return
            except Exception:
                continue

    async def layer_create(self, name, color="white", linetype="CONTINUOUS") -> CommandResult:
        def run():
            existed = True
            layers = self._doc.Layers
            try:
                lay = layers.Item(name)
            except Exception:
                lay = self._call(lambda: layers.Add(name))
                existed = False
            self._call(lambda: setattr(lay, "color", color_to_int(color)))
            if linetype:
                self._load_linetype(linetype)
                try:
                    self._call(lambda: setattr(lay, "Linetype", linetype))
                except Exception:
                    pass
            return CommandResult(ok=True, payload={"name": name, "existed": existed})
        return self._wrap(run)

    async def layer_set_current(self, name) -> CommandResult:
        def run():
            doc = self._doc
            self._call(lambda: setattr(doc, "ActiveLayer", doc.Layers.Item(name)))
            return CommandResult(ok=True, payload={"current_layer": name})
        return self._wrap(run)

    async def layer_set_properties(self, name, color=None, linetype=None, lineweight=None) -> CommandResult:
        def run():
            lay = self._doc.Layers.Item(name)
            if color is not None:
                self._call(lambda: setattr(lay, "color", color_to_int(color)))
            if linetype is not None:
                self._load_linetype(linetype)
                self._call(lambda: setattr(lay, "Linetype", linetype))
            if lineweight is not None:
                # AutoCAD lineweights are in 1/100 mm (e.g. 0.35 mm -> 35)
                value = float(str(lineweight).lower().replace("mm", ""))
                lw = int(round(value * 100)) if value < 3 else int(value)
                self._call(lambda: setattr(lay, "Lineweight", lw))
            return CommandResult(ok=True, payload={"name": name})
        return self._wrap(run)

    async def layer_set_extras(self, name, plottable=None, description=None) -> CommandResult:
        def run():
            lay = self._doc.Layers.Item(name)
            if plottable is not None:
                self._call(lambda: setattr(lay, "Plottable", bool(plottable)))
            if description is not None:
                self._call(lambda: setattr(lay, "Description", description))
            return CommandResult(ok=True, payload={"name": name})
        return self._wrap(run)

    def _layer_flag(self, name, prop, value, key) -> CommandResult:
        def run():
            lay = self._doc.Layers.Item(name)
            self._call(lambda: setattr(lay, prop, value))
            return CommandResult(ok=True, payload={"name": name, key: value})
        return self._wrap(run)

    async def layer_freeze(self, name) -> CommandResult:
        return self._layer_flag(name, "Freeze", True, "frozen")

    async def layer_thaw(self, name) -> CommandResult:
        return self._layer_flag(name, "Freeze", False, "frozen")

    async def layer_lock(self, name) -> CommandResult:
        return self._layer_flag(name, "Lock", True, "locked")

    async def layer_unlock(self, name) -> CommandResult:
        return self._layer_flag(name, "Lock", False, "locked")

    # ----------------------------------------------------------------- blocks

    async def block_list(self) -> CommandResult:
        def run():
            blocks = []
            coll = self._doc.Blocks
            for i in range(coll.Count):
                b = coll.Item(i)
                if not b.Name.startswith("*") and not b.IsLayout and not b.IsXRef:
                    blocks.append(b.Name)
            return CommandResult(ok=True, payload={"blocks": blocks})
        return self._wrap(run)

    def _insert(self, name, x, y, scale, rotation):
        return self._call(lambda: self._ms.InsertBlock(
            self._pt(x, y), name, float(scale), float(scale), float(scale), math.radians(rotation)))

    async def block_insert(self, name, x, y, scale=1.0, rotation=0.0, block_id=None) -> CommandResult:
        def run():
            ent = self._insert(name, x, y, scale, rotation)
            if block_id and ent.HasAttributes:
                for att in ent.GetAttributes():
                    if att.TagString.upper() == "ID":
                        att.TextString = block_id
            return CommandResult(ok=True, payload={"entity_type": "INSERT", "handle": ent.Handle})
        return self._wrap(run)

    async def block_insert_with_attributes(self, name, x, y, scale=1.0, rotation=0.0, attributes=None) -> CommandResult:
        def run():
            ent = self._insert(name, x, y, scale, rotation)
            values = {k.upper(): v for k, v in (attributes or {}).items()}
            if values and ent.HasAttributes:
                for att in ent.GetAttributes():
                    if att.TagString.upper() in values:
                        att.TextString = str(values[att.TagString.upper()])
            return CommandResult(ok=True, payload={"entity_type": "INSERT", "handle": ent.Handle})
        return self._wrap(run)

    async def block_get_attributes(self, entity_id) -> CommandResult:
        def run():
            ent = self._obj(entity_id)
            attribs = {}
            if ent.HasAttributes:
                for att in ent.GetAttributes():
                    attribs[att.TagString] = att.TextString
            return CommandResult(ok=True, payload={"attributes": attribs})
        return self._wrap(run)

    async def block_update_attribute(self, entity_id, tag, value) -> CommandResult:
        def run():
            ent = self._obj(entity_id)
            if ent.HasAttributes:
                for att in ent.GetAttributes():
                    if att.TagString.upper() == tag.upper():
                        att.TextString = value
                        return CommandResult(ok=True, payload={"tag": tag, "value": value})
            return CommandResult(ok=False, error=f"Attribute '{tag}' not found")
        return self._wrap(run)

    async def block_define(self, name, entities) -> CommandResult:
        def run():
            block = self._call(lambda: self._doc.Blocks.Add(self._pt(0, 0), name))
            for d in entities:
                etype = str(d.get("type", "LINE")).upper()
                if etype == "LINE":
                    block.AddLine(self._pt(d.get("x1", 0), d.get("y1", 0)), self._pt(d.get("x2", 0), d.get("y2", 0)))
                elif etype == "CIRCLE":
                    block.AddCircle(self._pt(d.get("cx", 0), d.get("cy", 0)), float(d.get("radius", 1)))
                elif etype in ("POLYLINE", "LWPOLYLINE"):
                    pts = d.get("points", [])
                    pl = block.AddLightWeightPolyline(self._doubles([c for p in pts for c in p[:2]]))
                    pl.Closed = bool(d.get("closed", False))
                elif etype == "ARC":
                    block.AddArc(self._pt(d.get("cx", 0), d.get("cy", 0)), float(d.get("radius", 1)),
                                 math.radians(d.get("start_angle", 0)), math.radians(d.get("end_angle", 90)))
                elif etype == "TEXT":
                    block.AddText(str(d.get("text", "")), self._pt(d.get("x", 0), d.get("y", 0)), float(d.get("height", 2.5)))
                elif etype == "ATTDEF":
                    block.AddAttribute(float(d.get("height", 2.5)), 0, d.get("prompt", d.get("tag", "TAG")),
                                       self._pt(d.get("x", 0), d.get("y", 0)), d.get("tag", "TAG"), d.get("default", ""))
            return CommandResult(ok=True, payload={"block": name, "entity_count": len(entities)})
        return self._wrap(run)

    # ------------------------------------------------------------- annotation

    async def create_text(self, x, y, text, height=2.5, rotation=0.0, layer=None) -> CommandResult:
        def run():
            ent = self._call(lambda: self._ms.AddText(text, self._pt(x, y), float(height)))
            if rotation:
                self._call(lambda: setattr(ent, "Rotation", math.radians(rotation)))
            return self._finish(ent, "TEXT", layer)
        return self._wrap(run)

    async def create_dimension_linear(self, x1, y1, x2, y2, dim_x, dim_y, layer=None) -> CommandResult:
        def run():
            beside = not min(x1, x2) <= dim_x <= max(x1, x2)
            within = min(y1, y2) <= dim_y <= max(y1, y2)
            vertical = beside if beside == within else abs(y2 - y1) > abs(x2 - x1)
            ent = self._call(lambda: self._ms.AddDimRotated(
                self._pt(x1, y1), self._pt(x2, y2), self._pt(dim_x, dim_y), math.pi / 2 if vertical else 0.0))
            return self._finish(ent, "DIMENSION", layer)
        return self._wrap(run)

    async def create_dimension_aligned(self, x1, y1, x2, y2, offset) -> CommandResult:
        def run():
            length = math.hypot(x2 - x1, y2 - y1) or 1.0
            nx, ny = -(y2 - y1) / length, (x2 - x1) / length
            mx, my = (x1 + x2) / 2 + nx * offset, (y1 + y2) / 2 + ny * offset
            ent = self._call(lambda: self._ms.AddDimAligned(self._pt(x1, y1), self._pt(x2, y2), self._pt(mx, my)))
            return CommandResult(ok=True, payload={"entity_type": "DIMENSION", "handle": ent.Handle})
        return self._wrap(run)

    async def create_dimension_angular(self, cx, cy, x1, y1, x2, y2) -> CommandResult:
        def run():
            a = (math.atan2(y1 - cy, x1 - cx) + math.atan2(y2 - cy, x2 - cx)) / 2
            r = max(math.hypot(x1 - cx, y1 - cy), math.hypot(x2 - cx, y2 - cy)) * 0.8
            ent = self._call(lambda: self._ms.AddDim3PointAngular(
                self._pt(cx, cy), self._pt(x1, y1), self._pt(x2, y2),
                self._pt(cx + r * math.cos(a), cy + r * math.sin(a))))
            return CommandResult(ok=True, payload={"entity_type": "DIMENSION", "handle": ent.Handle})
        return self._wrap(run)

    async def create_dimension_radius(self, cx, cy, radius, angle) -> CommandResult:
        def run():
            a = math.radians(angle)
            ent = self._call(lambda: self._ms.AddDimRadial(
                self._pt(cx, cy), self._pt(cx + radius * math.cos(a), cy + radius * math.sin(a)), float(radius) * 0.5))
            return CommandResult(ok=True, payload={"entity_type": "DIMENSION", "handle": ent.Handle})
        return self._wrap(run)

    async def create_leader(self, points, text) -> CommandResult:
        def run():
            if len(points) < 2:
                raise ValueError("Leader needs at least 2 points")
            last = points[-1]
            mtext = self._call(lambda: self._ms.AddMText(self._pt(last[0], last[1]), 0.0, text))
            flat = [c for p in points for c in (p[0], p[1], 0.0)]
            ent = self._call(lambda: self._ms.AddLeader(self._doubles(flat), mtext, 2))  # acLineWithArrow
            return CommandResult(ok=True, payload={"entity_type": "LEADER", "handle": ent.Handle})
        return self._wrap(run)

    # ------------------------------------------------------------------- view

    def _zoom_skipped(self) -> CommandResult | None:
        # Application.Zoom* acts on the active tab; never zoom the drawing the user is in.
        if self._is_active():
            return None
        return CommandResult(ok=True, payload={
            "zoomed": False,
            "note": "Bo qua zoom: ban ve dich khong phai tab dang mo, khong dung vao tab ban dang lam viec. "
                    "/ Zoom skipped: the target drawing is not the active tab.",
        })

    async def zoom_extents(self) -> CommandResult:
        def run():
            skipped = self._zoom_skipped()
            if skipped:
                return skipped
            self._call(lambda: self._app.ZoomExtents())
            return CommandResult(ok=True, payload={"zoomed": "extents"})
        return self._wrap(run)

    async def zoom_window(self, x1, y1, x2, y2) -> CommandResult:
        def run():
            skipped = self._zoom_skipped()
            if skipped:
                return skipped
            self._call(lambda: self._app.ZoomWindow(self._pt(x1, y1), self._pt(x2, y2)))
            return CommandResult(ok=True, payload={"zoomed": [x1, y1, x2, y2]})
        return self._wrap(run)

    async def get_screenshot(self) -> CommandResult:
        try:
            hwnd = int(self._app.HWND)
            try:
                import win32gui
                if win32gui.IsIconic(hwnd):
                    return CommandResult(ok=False, error=(
                        "AutoCAD dang thu nho nen anh chup se trong; viec ve van chay binh thuong. "
                        "Mo lai cua so AutoCAD neu can anh. / AutoCAD is minimised; drawing continues."))
            except ImportError:
                pass
            if self._screenshot is None:
                from autocad_mcp.screenshot import Win32ScreenshotProvider
                self._screenshot = Win32ScreenshotProvider(int(self._app.HWND))
            data = self._screenshot.capture()
            if data:
                return CommandResult(ok=True, payload=data)
            return CommandResult(ok=False, error="Screenshot failed")
        except Exception as exc:
            return CommandResult(ok=False, error=f"Screenshot failed: {exc}")
