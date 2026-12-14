"""COM backend keeps drawing in the chosen DWG while the user works elsewhere.

Fake AutoCAD object model, no Windows needed. Real AutoCAD behaviour (minimised window,
another program in front, user typing) is not exercised here.
"""

import pytest

from autocad_mcp.backends import com_backend
from autocad_mcp.backends.com_backend import ComBackend, guarded_send, same_document


class Ent:
    n = 0x200

    def __init__(self):
        Ent.n += 1
        self.Handle = format(Ent.n, "X")
        self.Layer = "0"


class MS:
    def __init__(self):
        self.items = []

    @property
    def Count(self):
        return len(self.items)

    def Item(self, i):
        return self.items[i]

    def AddLine(self, p1, p2):
        e = Ent()
        self.items.append(e)
        return e


class Doc:
    def __init__(self, app, full, name=None):
        self.Application = app
        self.FullName = full
        self.Name = name or full.replace("\\", "/").split("/")[-1]
        self.ModelSpace = MS()
        self.ReadOnly = False
        self.sent = []
        self.closed = False

    def __getattribute__(self, item):
        if item not in ("closed", "__dict__") and object.__getattribute__(self, "closed"):
            raise OSError("object disconnected")
        return object.__getattribute__(self, item)

    def Activate(self):
        self.Application.ActiveDocument = self

    def SendCommand(self, text):
        self.sent.append(text)


class Docs:
    def __init__(self, app):
        self.app = app
        self.items = []

    @property
    def Count(self):
        return len(self.items)

    def Item(self, i):
        return self.items[i]

    def Open(self, path):
        d = Doc(self.app, path)
        self.items.append(d)
        self.app.opened.append(path)
        return d

    def Add(self):
        d = Doc(self.app, "", f"Drawing{len(self.items) + 1}.dwg")
        self.items.append(d)
        return d


class State:
    def __init__(self, app):
        self.app = app

    @property
    def IsQuiescent(self):
        return self.app.quiescent


class App:
    Version = "25.0s"
    HWND = 1

    def __init__(self):
        self.opened = []
        self.zooms = 0
        self.quiescent = True
        self.Documents = Docs(self)
        self.ActiveDocument = self.Documents.Add()

    def GetAcadState(self):
        return State(self)

    def ZoomExtents(self):
        self.zooms += 1


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(ComBackend, "_pt", staticmethod(lambda x, y, z=0.0: (x, y, z)))
    monkeypatch.setattr(com_backend.time, "sleep", lambda s: None)
    target = tmp_path / "Quay A.dwg"
    target.write_bytes(b"AC1032")
    app = App()
    return app, ComBackend(app=app), str(target)


async def test_open_named_file_and_draw_there_after_user_switches_tab(setup):
    app, backend, path = setup
    r = await backend.drawing_open(path)
    assert r.ok and r.payload["target_is_active_tab"] and not r.payload["reused_open_drawing"]
    target = app.ActiveDocument

    other = app.Documents.Add()
    other.Activate()  # the user clicks another drawing tab while MCP works
    line = await backend.create_line(0, 0, 100, 0)
    assert line.ok
    assert target.ModelSpace.Count == 1 and other.ModelSpace.Count == 0
    assert app.ActiveDocument is other  # MCP did not switch the user's tab back


async def test_open_reuses_already_open_drawing(setup):
    app, backend, path = setup
    await backend.drawing_open(path)
    again = await backend.drawing_open(path.replace("/", "\\").upper(), activate=False)
    assert again.ok and again.payload["reused_open_drawing"]
    assert app.opened == [path]


async def test_open_without_activate_leaves_user_tab(setup):
    app, backend, path = setup
    user_doc = app.ActiveDocument
    r = await backend.drawing_open(path, activate=False)
    assert r.ok and not r.payload["target_is_active_tab"]
    assert app.ActiveDocument is user_doc


async def test_open_missing_file_is_an_error_not_a_new_drawing(setup):
    app, backend, path = setup
    r = await backend.drawing_open(path + ".khong-co")
    assert not r.ok and "File not found" in r.error
    assert app.opened == []


async def test_read_only_open_warns(setup, monkeypatch):
    app, backend, path = setup
    real_open = app.Documents.Open

    def ro_open(p):
        d = real_open(p)
        d.ReadOnly = True
        return d

    monkeypatch.setattr(app.Documents, "Open", ro_open)
    r = await backend.drawing_open(path)
    assert r.ok and r.payload["read_only"] and "warning" in r.payload


async def test_typed_command_refused_when_target_not_active(setup):
    app, backend, path = setup
    await backend.drawing_open(path)
    target = app.ActiveDocument
    other = app.Documents.Add()
    other.Activate()
    r = await backend.execute_lisp('(command "_.U")')
    assert not r.ok and "tab" in r.error
    assert target.sent == [] and other.sent == []
    assert app.ActiveDocument is other


async def test_typed_command_waits_for_user_command_then_sends(setup, monkeypatch):
    app, backend, path = setup
    await backend.drawing_open(path)
    target = app.ActiveDocument
    checks = {"n": 0}

    class Busy:
        @property
        def IsQuiescent(self):
            checks["n"] += 1
            return checks["n"] > 2  # user finishes their command on the third look

    monkeypatch.setattr(app, "GetAcadState", lambda: Busy())
    r = await backend.undo()
    assert r.ok and target.sent == ['(command "_.U")\n'] and checks["n"] == 3


async def test_typed_command_gives_up_while_user_stays_in_command(setup, monkeypatch):
    app, backend, path = setup
    await backend.drawing_open(path)
    app.quiescent = False
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(com_backend.time, "monotonic", lambda: next(clock))
    r = await backend.execute_lisp("(princ)")
    assert not r.ok and "Esc" in r.error and app.ActiveDocument.sent == []


async def test_zoom_skipped_when_target_not_active(setup):
    app, backend, path = setup
    await backend.drawing_open(path)
    app.Documents.Add().Activate()
    r = await backend.zoom_extents()
    assert r.ok and r.payload["zoomed"] is False and app.zooms == 0


async def test_zoom_runs_when_target_active(setup):
    app, backend, path = setup
    await backend.drawing_open(path)
    r = await backend.zoom_extents()
    assert r.ok and app.zooms == 1


async def test_closed_target_is_an_error_not_a_redirect(setup):
    app, backend, path = setup
    await backend.drawing_open(path)
    target = app.ActiveDocument
    other = app.Documents.Add()
    other.Activate()
    target.closed = True
    r = await backend.create_line(0, 0, 1, 1)
    assert not r.ok and "dong" in r.error
    assert other.ModelSpace.Count == 0


async def test_target_pins_current_tab(setup):
    app, backend, path = setup
    await backend.drawing_open(path)
    other = app.Documents.Add()
    other.Activate()
    r = await backend.drawing_target()
    assert r.ok and r.payload["target_is_active_tab"]
    await backend.create_line(0, 0, 1, 1)
    assert other.ModelSpace.Count == 1


async def test_first_use_pins_active_drawing(setup):
    app, backend, _ = setup
    first = app.ActiveDocument
    await backend.create_line(0, 0, 1, 1)
    app.Documents.Add().Activate()
    await backend.create_line(0, 0, 2, 2)
    assert first.ModelSpace.Count == 2


def test_busy_wait_has_a_deadline(monkeypatch):
    monkeypatch.setattr(com_backend.time, "sleep", lambda s: None)
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(com_backend.time, "monotonic", lambda: next(clock))

    class Busy(Exception):
        hresult = -2147418111

    def always_busy():
        raise Busy()

    with pytest.raises(RuntimeError, match="ban"):
        ComBackend._call(always_busy, wait=20)


def test_same_document_by_path_or_name():
    class D:
        def __init__(self, full, name):
            self.FullName, self.Name = full, name

    assert same_document(D("C:\\A\\x.dwg", "x.dwg"), D("c:/a/X.DWG", "X.DWG"))
    assert not same_document(D("C:/a/x.dwg", "x.dwg"), D("C:/a/y.dwg", "y.dwg"))
    assert same_document(D("", "Drawing1.dwg"), D("", "Drawing1.dwg"))


def test_guarded_send_without_application_still_sends():
    class D:
        def __init__(self):
            self.sent = []

        def SendCommand(self, t):
            self.sent.append(t)

    d = D()
    guarded_send(d, "_.AUDIT")
    assert d.sent == ["_.AUDIT\n"]
