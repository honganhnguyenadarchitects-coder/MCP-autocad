"""COM backend tests against a fake AutoCAD object model (no Windows needed)."""

import math

import pytest

from autocad_mcp.backends import com_backend
from autocad_mcp.backends.com_backend import ComBackend, color_to_int


class FakeEntity:
    _next = 0x100

    def __init__(self, kind, **props):
        FakeEntity._next += 1
        self.Handle = format(FakeEntity._next, "X")
        self.ObjectName = kind
        self.Layer = "0"
        self.Closed = False
        self.__dict__.update(props)


class FakeCollection:
    def __init__(self):
        self.items = []

    @property
    def Count(self):
        return len(self.items)

    def Item(self, key):
        if isinstance(key, int):
            return self.items[key]
        for item in self.items:
            if item.Name == key:
                return item
        raise KeyError(key)


class FakeLayers(FakeCollection):
    def Add(self, name):
        layer = FakeEntity("AcDbLayerTableRecord", Name=name, color=7, Linetype="Continuous")
        self.items.append(layer)
        return layer


class FakeModelSpace(FakeCollection):
    def _add(self, kind, **props):
        ent = FakeEntity(kind, **props)
        self.items.append(ent)
        return ent

    def AddLine(self, p1, p2):
        return self._add("AcDbLine", StartPoint=p1, EndPoint=p2)

    def AddCircle(self, c, r):
        return self._add("AcDbCircle", Center=c, Radius=r)

    def AddLightWeightPolyline(self, coords):
        return self._add("AcDbPolyline", Coordinates=coords)

    def AddArc(self, c, r, a1, a2):
        return self._add("AcDbArc", Center=c, Radius=r, StartAngle=a1, EndAngle=a2)

    def AddText(self, text, p, h):
        return self._add("AcDbText", TextString=text, InsertionPoint=p, Height=h, Rotation=0.0)

    def AddDimRotated(self, p1, p2, at, rot):
        return self._add("AcDbRotatedDimension", Rotation=rot)


class FakeDoc:
    def __init__(self):
        self.ModelSpace = FakeModelSpace()
        self.Layers = FakeLayers()
        self.Layers.Add("0")
        self.Name = "Drawing1.dwg"
        self.FullName = "C:/tmp/Drawing1.dwg"
        self.vars = {}
        self.sent = []

    def HandleToObject(self, handle):
        for e in self.ModelSpace.items:
            if e.Handle == handle:
                return e
        raise KeyError(handle)

    def SetVariable(self, name, value):
        self.vars[name] = value

    def SendCommand(self, text):
        self.sent.append(text)


class FakeDocuments:
    Count = 1


class FakeApp:
    Version = "25.0s (LMS Tech)"

    def __init__(self):
        self.ActiveDocument = FakeDoc()
        self.Documents = FakeDocuments()


@pytest.fixture
def backend(monkeypatch):
    monkeypatch.setattr(ComBackend, "_pt", staticmethod(lambda x, y, z=0.0: (float(x), float(y), float(z))))
    monkeypatch.setattr(ComBackend, "_doubles", staticmethod(lambda values: tuple(float(v) for v in values)))
    return ComBackend(app=FakeApp())


async def test_initialize_and_status(backend):
    assert (await backend.initialize()).ok
    status = await backend.status()
    assert status.ok and status.payload["backend"] == "com"


async def test_entities_get_layer_and_radians(backend):
    r = await backend.create_line(0, 0, 100, 0, layer="A-TUONG")
    assert r.ok and r.payload["handle"]
    doc = backend._app.ActiveDocument
    assert doc.Layers.Item("A-TUONG")
    assert doc.HandleToObject(r.payload["handle"]).Layer == "A-TUONG"

    arc = await backend.create_arc(0, 0, 10, 0, 90)
    ent = doc.HandleToObject(arc.payload["handle"])
    assert ent.EndAngle == pytest.approx(math.pi / 2)

    poly = await backend.create_polyline([[0, 0], [10, 0], [10, 10]], closed=True)
    ent = doc.HandleToObject(poly.payload["handle"])
    assert ent.Closed and ent.Coordinates == (0, 0, 10, 0, 10, 10)

    text = await backend.create_text(0, 0, "A", 250, rotation=90)
    assert doc.HandleToObject(text.payload["handle"]).Rotation == pytest.approx(math.pi / 2)


async def test_dimension_and_dimscale(backend):
    r = await backend.create_dimension_linear(0, 0, 0, 3000, 500, 1500, layer="A-KICHTHUOC")
    assert r.ok
    ent = backend._app.ActiveDocument.HandleToObject(r.payload["handle"])
    assert ent.Rotation == pytest.approx(math.pi / 2) and ent.Layer == "A-KICHTHUOC"
    assert (await backend.set_dimension_scale(100)).ok
    assert backend._app.ActiveDocument.vars["DIMSCALE"] == 100.0


async def test_architecture_draws_through_com(backend):
    from autocad_mcp import architecture as arch

    prims = arch.room_primitives(0, 0, 3600, 4200, 200, name="P.NGU",
                                 openings=[{"side": "bottom", "width": 900, "type": "door"}])
    result = await arch.draw(backend, prims)
    assert result.ok, result.payload["errors"]
    assert result.payload["created"] == len(prims)


async def test_busy_call_is_retried(monkeypatch):
    monkeypatch.setattr(com_backend.time, "sleep", lambda s: None)
    calls = {"n": 0}

    class Busy(Exception):
        hresult = -2147418111

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise Busy()
        return "ok"

    assert ComBackend._call(flaky) == "ok" and calls["n"] == 3


def test_color_to_int():
    assert color_to_int("red") == 1
    assert color_to_int("8") == 8
    assert color_to_int(None) == 7


def test_detect_backend_com_requires_windows(monkeypatch):
    from autocad_mcp import config

    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "com")
    monkeypatch.setattr(config, "WIN32_AVAILABLE", False)
    with pytest.raises(RuntimeError):
        config.detect_backend()
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "auto")
    assert config.detect_backend() == "ezdxf"
