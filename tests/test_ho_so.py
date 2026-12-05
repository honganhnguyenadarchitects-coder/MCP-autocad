"""Tests for ho_so (construction document set preparation).

Pure logic is tested directly; the AutoCAD side runs against a fake COM object model only
(no Windows here), so real-AutoCAD behavior still has to be verified on the user's machine.
"""

import openpyxl
import pytest

from autocad_mcp import ho_so_com as hc
from autocad_mcp import ho_so_trien_khai as hs

# ----------------------------------------------------------------- pure logic


def test_forbidden_path_detects_cu_word_only():
    assert hs.forbidden_path(r"D:\WORK\Ban ve cũ\plan.dwg")
    assert hs.forbidden_path("HSKT_CŨ.dwg")
    assert not hs.forbidden_path(r"D:\WORK\Cù Lao\plan.dwg")
    assert not hs.forbidden_path(r"D:\WORK\cũng\plan.dwg")
    assert not hs.forbidden_path(None)


def test_infer_stair_from_rise():
    r = hs.infer_stair(3300)
    assert r["risers"] == 19
    assert 150 <= r["riser_mm"] <= 175
    assert 260 <= r["tread_mm"] <= 300
    assert r["ok"]


def test_check_brief_lists_questions_and_infers():
    out = hs.check_brief({"project_name": "EHB", "base_dwg": r"D:\x\mat bang cũ.dwg",
                          "floor_levels": {"tang 1": 0, "lung": 1650}}, ["stair", "pendant", "counter"])
    keys = {q["key"] for q in out["questions"]}
    assert "ceiling_heights" in keys and "pendant_rules" in keys and "counter_height_mm" in keys
    assert out["errors"] and out["errors"][0]["key"] == "base_dwg"
    stair = next(i for i in out["inferred"] if i["key"] == "stair")
    assert stair["risers"] == 10
    assert not out["complete"]


def test_pendant_tags_heights_and_ceiling_warning():
    prims, rep = hs.pendant_tags([{"x": 0, "y": 0, "over": "table"},
                                  {"x": 1000, "y": 0},
                                  {"x": 2000, "y": 0, "H_mm": 2400, "drop_mm": 500}], ceiling_mm=2850)
    assert [p["text"] for p in prims] == ["H=1950", "H=2850", "H=2400"]
    assert any("tran" in w for w in rep[1]["warnings"]) is False
    assert any("tran" in w for w in rep[2]["warnings"])
    assert all(p["layer"] == "E-LITE-IDEN" for p in prims)


def test_detect_features():
    f = hs.detect_features(["Den treo PH5", "Bon cau TOTO", "Ghe GT-01", "A-FLOR-STRS", "Quay bar"])
    assert {"pendant", "toilet", "furniture", "counter"} <= set(f)


@pytest.mark.parametrize("name,target", [
    ("xref- Material _WELLNESS$0$TUONG", "A-WALL"),
    ("G_wall_int$0$Tuong gach", "A-WALL"),
    ("DIM TRUC", "A-GRID-DIMS"),
    ("Kích thước", "A-ANNO-DIMS"),
    ("Trục", "A-GRID"),
    ("HATCH SAN", "A-FLOR-PATT"),
    ("Tường xây mới", "A-WALL-NEWW"),
    ("Đèn trang trí", "E-LITE-DECO"),
    ("Thiết bị vệ sinh", "A-FLOR-PFIX"),
    ("Bồn cây", "L-PLNT-BEDS"),
    ("Net thay", "A-SECT-MBND"),
])
def test_classify_layer_rules(name, target):
    r = hs.classify_layer(name)
    assert r["action"] == "merge"
    assert r["target"] == target


def test_classify_layers_keep_skip_review():
    out = hs.classify_layers(["0", "Defpoints", "A-WALL", "X-NEN|A-WALL", "ABC123", "A-ZZZZ"])
    actions = {r["layer"]: r["action"] for r in out["rows"]}
    assert actions == {"0": "keep", "Defpoints": "keep", "A-WALL": "keep", "X-NEN|A-WALL": "skip",
                       "ABC123": "review", "A-ZZZZ": "review"}
    assert out["summary"]["review"] == 2
    assert hs.classify_layer("G_wall_int$0$Ground floor plan")["action"] == "review"


def test_sheet_plan_numbering_like_ntd():
    scope = {"toilets": [{"name": "WC chung"}], "counters": [{"prefix": "QB", "name": "Quay bar", "segments": ["B"]}],
             "furniture": ["G-01", "B-01"], "planters": ["BC1"], "decorative_lights": True, "stair": True}
    reg = hs.build_register(hs.default_sheet_plan(scope))
    nums = [s["number"] for s in reg["sheets"]]
    assert nums[0] == "KT-00"
    assert "HT-01" in nums and "KT-01" in nums and "VS-01" in nums and "QB-01" in nums and "NT-01" in nums
    assert nums.index("HT-01") < nums.index("KT-01") < nums.index("VS-01") < nums.index("QB-01")
    assert reg["problems"] == []
    kt1 = hs.find_sheet(reg, "kt-tuong-moi")
    assert kt1["number"] == "KT-01" and kt1["layout_name"] == "KT-01 MAT BANG TUONG XAY MOI"
    covers = [s for s in reg["sheets"] if s["kind"] == "cover"]
    assert all(c["number"] == "--" for c in covers)


def test_register_reports_duplicates_and_leaked_layout_numbers():
    sheets = [{"prefix": "KT", "title": "MAT BANG", "key": "a", "number": "KT-08"},
              {"prefix": "KT", "title": "MAT TIEN", "key": "b", "number": "KT-08"},
              {"prefix": "KT2", "title": "32.CHI TIET DEN", "key": "c"}]
    reg = hs.build_register(sheets, covers=False)
    assert any("KT-08" in p for p in reg["problems"])
    assert any("32.CHI TIET" in p for p in reg["problems"])


def test_reference_text_follows_renumbering():
    reg = hs.build_register(hs.default_sheet_plan({"toilets": [{"name": "WC"}]}))
    key = next(s["key"] for s in reg["sheets"] if s["prefix"] == "VS" and s["kind"] == "sheet")
    assert hs.reference_text("CHI TIET VE SINH", reg, key).endswith("VS-01")
    hs.find_sheet(reg, key)["number"] = "VS-05"
    assert hs.reference_text("CHI TIET VE SINH", reg, key).endswith("VS-05")


def test_fit_scale_and_arrange_counter_sheet():
    assert hs.fit_scale(4215, 3630, 180, 120, [25, 30, 35, 40, 50]) == 35
    views = [{"name": "MAT DUNG KHONG CANH B", "kind": "elevation", "extents": [0, 0, 3630, 1100]},
             {"name": "MAT DUNG B", "kind": "elevation", "extents": [0, 2000, 3630, 3100]}]
    arr = hs.arrange_views(views, "A3")
    assert arr["scale"] == 25
    assert arr["grid"] == [2, 1]
    a, b = arr["viewports"]
    assert a["paper_center"][1] > b["paper_center"][1]
    for v in arr["viewports"]:
        assert v["scale_text"] == "TL: 1/25"


def test_arrange_reports_when_nothing_fits():
    arr = hs.arrange_views([{"name": "X", "kind": "toilet", "extents": [0, 0, 60000, 40000]}])
    assert arr["viewports"] == [] and "error" in arr


def test_read_spec_and_notes(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["EVERY HALF COFFEE ROASTERS"])
    ws.append(["Mã", "Mô tả", "Khu vực", "Kiểu/ chủng loại", "Kích cỡ (mm)", "Màu sắc"])
    ws.append(["A. SÀN"])
    ws.append(["F01", "Gạch porcelain", "Sảnh", "Vân terrazzo", "300x600", "Xám nhạt"])
    ws.append(["F02", "Sỏi rải", "Bồn cây", "Sỏi vàng", "Theo kích thước thực tế", "Vàng"])
    ws.append([None, "Sơn nước", "Tường", "", "", "Trắng"])
    p = tmp_path / "spec.xlsx"
    wb.save(p)
    spec = hs.read_spec(str(p))
    assert [r["code"] for r in spec["rows"]] == ["F01", "F02", ""]
    assert spec["rows"][0]["section"] == "A. SÀN"
    note = hs.spec_note(spec["rows"][0])
    assert note == "Gạch porcelain 300x600, mau theo thiet ke chon (F01)"
    assert "Xám" not in note and "terrazzo" not in note
    assert hs.spec_note(spec["rows"][1]) == "Sỏi rải, mau theo thiet ke chon (F02)"
    assert spec["warnings"]
    rows = hs.spec_table_rows(spec["rows"])
    assert rows[0] == ["MA", "VAT LIEU", "KHU VUC", "QUY CACH"]


def test_read_spec_refuses_cu_file(tmp_path):
    with pytest.raises(ValueError):
        hs.read_spec(str(tmp_path / "spec cũ.xlsx"))


def test_assign_item_codes_groups_identical_definitions():
    items = [{"definition": "Ghe GT", "x": 0, "y": 0}, {"definition": "Ghe GT", "x": 500, "y": 0},
             {"definition": "Ban tron 600", "x": 250, "y": 400}, {"definition": "*U12", "x": 9, "y": 9},
             {"definition": "Ghe bar BS", "x": 1, "y": 1}]
    out = hs.assign_item_codes(items)
    by_def = {r["definition"]: r for r in out["codes"]}
    assert by_def["Ghe GT"]["code"] == "G-01" and by_def["Ghe GT"]["count"] == 2
    assert by_def["Ban tron 600"]["code"] == "B-01"
    assert by_def["Ghe bar BS"]["code"] == "GD-01"
    assert any(r["definition"] == "*U12" for r in out["review"])
    tags = hs.item_tag_prims(out)
    assert len(tags) == 5 and {t["layer"] for t in tags} == {"A-FURN-IDEN"}


def test_detail_types_complete():
    for key in ("counter", "toilet", "furniture", "logo", "artwork", "planter"):
        assert hs.DETAIL_TYPES[key]["views"]
    slab = hs.DETAIL_TYPES["planter"]["buildups"]["on_slab"]["layers"]
    assert any("Chong tham" in s for s in slab) and any("Vai dia" in s for s in slab)


# --------------------------------------------------------------- fake COM


class Obj:
    _n = 0x200

    def __init__(self, **kw):
        Obj._n += 1
        self.Handle = format(Obj._n, "X")
        self.__dict__.update(kw)


class Coll:
    def __init__(self, items=None):
        self.items = list(items or [])

    @property
    def Count(self):
        return len(self.items)

    def Item(self, key):
        if isinstance(key, int):
            return self.items[key]
        for it in self.items:
            if it.Name == key:
                return it
        raise KeyError(key)


class Layer(Obj):
    def __init__(self, name, coll):
        super().__init__(Name=name, Lock=False, color=7, Linetype="Continuous", Lineweight=-3,
                         Plottable=True, Description="")
        self._coll = coll

    def Delete(self):
        self._coll.items.remove(self)


class Layers(Coll):
    def Add(self, name):
        lay = Layer(name, self)
        self.items.append(lay)
        return lay


class Linetypes(Coll):
    def Load(self, name, file):
        self.items.append(Obj(Name=name))


class Space(Coll):
    def __init__(self, name="*Model_Space", items=None):
        super().__init__(items)
        self.Name = name
        self.IsXRef = False

    def _add(self, **kw):
        o = Obj(Layer="0", **kw)
        self.items.append(o)
        return o

    def AddLightWeightPolyline(self, coords):
        return self._add(ObjectName="AcDbPolyline", Coordinates=coords, Closed=False)

    def AddMText(self, pt, width, text):
        return self._add(ObjectName="AcDbMText", InsertionPoint=pt, TextString=text, Height=2.5)

    def AddText(self, text, pt, h):
        return self._add(ObjectName="AcDbText", TextString=text, InsertionPoint=pt, Height=h)

    def AddPViewport(self, center, w, h):
        return self._add(ObjectName="AcDbViewport", Center=center, Width=w, Height=h,
                         ViewportOn=False, CustomScale=1.0, DisplayLocked=False)

    def AttachExternalReference(self, path, name, pt, sx, sy, sz, rot, overlay):
        return self._add(ObjectName="AcDbBlockReference", Name=name, Path=path, Overlay=overlay)

    def AddTable(self, pt, rows, cols, rh, cw):
        t = FakeTable(rows, cols)
        self.items.append(t)
        return t


class FakeTable(Obj):
    def __init__(self, rows, cols):
        super().__init__(ObjectName="AcDbTable", Layer="0")
        self.Rows, self.Columns = rows, cols
        self.cells = {}

    def SetText(self, r, c, v):
        assert r < self.Rows and c < self.Columns
        self.cells[(r, c)] = v

    def SetColumnWidth(self, c, w):
        pass

    def GetRowHeight(self, r):
        return 6.0

    def InsertRows(self, at, h, n):
        self.Rows += n


class Layout(Obj):
    def __init__(self, name):
        super().__init__(Name=name, TabOrder=0)
        self.Block = Space(f"*Paper_Space_{name}")


class Layouts(Coll):
    def __init__(self, blocks):
        super().__init__([Layout("Model")])
        self.blocks = blocks

    def Add(self, name):
        lo = Layout(name)
        self.items.append(lo)
        self.blocks.items.append(lo.Block)
        return lo


class Doc:
    def __init__(self):
        self.FullName = r"D:\WORK\HSKT_Claude\test.dwg"
        self.Layers = Layers()
        for n in ("0", "TUONG", "xref- Material _WELLNESS$0$TEXT VN", "LAYER LA"):
            self.Layers.Add(n)
        self.Linetypes = Linetypes([Obj(Name="Continuous")])
        self.ModelSpace = Space()
        self.Blocks = Coll([self.ModelSpace, Space("Ghe GT"), Space("X-NEN")])
        self.Blocks.items[2].IsXRef = True
        self.Blocks.items[2].Path = "X-NEN.dwg"
        self.Layouts = Layouts(self.Blocks)
        self.TextStyles = Coll([Obj(Name="Standard")])
        self.DimStyles = Coll([Obj(Name="ISO-25")])
        self.sent = []
        self.vars = {"INSUNITS": 4}
        self.handles = {}
        self.ActiveSpace = 1
        self.MSpace = False
        self.purged = 0

    def GetVariable(self, n):
        return self.vars[n]

    def SetVariable(self, n, v):
        self.vars[n] = v

    def SendCommand(self, c):
        self.sent.append(c)

    def PurgeAll(self):
        self.purged += 1

    def HandleToObject(self, h):
        for blk in self.Blocks.items:
            for it in blk.items:
                if it.Handle == h:
                    return it
        raise KeyError(h)


def _seed(doc):
    ms = doc.ModelSpace
    ms.items.append(Obj(ObjectName="AcDbLine", Layer="TUONG"))
    ms.items.append(Obj(ObjectName="AcDbLine", Layer="xref- Material _WELLNESS$0$TEXT VN"))
    ms.items.append(Obj(ObjectName="AcDbBlockReference", Layer="0", EffectiveName="Ghe GT", Name="Ghe GT",
                        InsertionPoint=(10.0, 20.0, 0.0)))
    ms.items.append(Obj(ObjectName="AcDbBlockReference", Layer="0", EffectiveName="Ghe GT", Name="Ghe GT",
                        InsertionPoint=(510.0, 20.0, 0.0)))
    doc.Blocks.items[1].items.append(Obj(ObjectName="AcDbLine", Layer="TUONG"))


def test_survey_fake():
    doc = Doc()
    _seed(doc)
    s = hc.survey(doc)
    assert s["block_usage"] == {"Ghe GT": 2}
    assert s["xrefs"] == [{"name": "X-NEN", "path": "X-NEN.dwg"}]
    assert "xref- Material _WELLNESS$0$TEXT VN" in s["bound_xref_layers"]
    assert "furniture" in s["features"]
    assert "LAYER LA" in s["unused_layers_in_model"]
    assert s["forbidden_name"] is False


def test_merge_layers_moves_entities_everywhere_and_deletes():
    doc = Doc()
    _seed(doc)
    plan = hs.classify_layers([lay.Name for lay in doc.Layers.items])
    assert plan["mapping"]["TUONG"] == "A-WALL"
    assert plan["mapping"]["xref- Material _WELLNESS$0$TEXT VN"] == "A-ANNO-TEXT"
    out = hc.merge_layers(doc, plan["mapping"])
    assert out["moved"]["TUONG"] == 2  # model space + inside block definition
    assert "TUONG" in out["deleted"]
    names = {lay.Name for lay in doc.Layers.items}
    assert "TUONG" not in names and "A-WALL" in names
    wall = doc.Layers.Item("A-WALL")
    assert wall.Lineweight == 50 and wall.Description.startswith("Walls")


def test_ensure_layers_loads_linetype_and_nonplot():
    doc = Doc()
    hc.ensure_layers(doc, {k: hs.STANDARD_LAYERS[k] for k in ("A-GRID", "G-ANNO-NPLT")})
    assert doc.Layers.Item("A-GRID").Linetype == "CENTER"
    assert doc.Layers.Item("G-ANNO-NPLT").Plottable is False


def test_setup_styles_sends_commands():
    doc = Doc()
    out = hc.setup_styles(doc)
    assert any("-DIMSTYLE _AN" in c for c in doc.sent)
    assert any("1:35" in c for c in doc.sent)
    assert doc.vars["DIMTXT"] == 2.5
    assert out["dim_style"] == "EH-DIM"


def test_purge_audit():
    doc = Doc()
    hc.purge_audit(doc)
    assert doc.purged == 3 and any("AUDIT" in c for c in doc.sent)


def test_create_layout_viewports_fake():
    doc = Doc()
    reg = hs.build_register(hs.default_sheet_plan({"counters": [{"prefix": "QB", "name": "Quay bar"}]}))
    sh = next(s for s in reg["sheets"] if s["number"] == "QB-03")
    views = [{**v, "extents": [0, 0, 3630, 1100]} for v in sh["views"]]
    arr = hs.arrange_views(views)
    r = hc.create_layout(doc, sh, arr, titleblock_xref=r"D:\XREF\X-KHUNG-TEN-A3.dwg")
    lo = doc.Layouts.Item(sh["layout_name"])
    vps = [o for o in lo.Block.items if getattr(o, "ObjectName", "") == "AcDbViewport"]
    assert len(vps) == 2
    assert all(v.DisplayLocked and v.Layer == "G-ANNO-NPLT" for v in vps)
    assert vps[0].CustomScale == pytest.approx(1 / 25)
    titles = [o.TextString for o in lo.Block.items if getattr(o, "ObjectName", "") == "AcDbText"]
    assert "TL: 1/25" in titles
    assert "titleblock" in r
    assert any("sheet_info" in e for e in r["errors"])  # block EH-SHEET-INFO not defined in the fake


def test_callout_and_refresh_after_renumber():
    doc = Doc()
    reg = hs.build_register(hs.default_sheet_plan({"toilets": [{"name": "WC"}]}))
    key = next(s["key"] for s in reg["sheets"] if s["prefix"] == "VS" and s["kind"] == "sheet")
    r = hc.callout(doc, [0, 0, 3000, 2000], "CHI TIET VE SINH", key, reg)
    assert r["text_value"].endswith("VS-01")
    hs.find_sheet(reg, key)["number"] = "VS-02"
    out = hc.refresh_references(doc, reg)
    assert out["updated"] == [r["text"]]
    assert doc.HandleToObject(r["text"]).TextString.endswith("VS-02")


def test_tables_fake():
    doc = Doc()
    reg = hs.build_register(hs.default_sheet_plan({}))
    t = hc.sheet_list_table(doc.ModelSpace, reg)
    assert t["rows"] == len(reg["sheets"]) - 1
    rows = [["MA", "VAT LIEU"], ["F01", "Gach 300x600"]]
    r = hc.table_from_rows(doc.ModelSpace, rows, title="BANG VAT LIEU")
    rows.append(["F02", "Soi"])
    u = hc.update_table(doc, r["handle"], rows)
    assert u["rows"] == 4
    assert doc.HandleToObject(r["handle"]).cells[(3, 0)] == "F02"


def test_block_instances_feed_item_codes():
    doc = Doc()
    _seed(doc)
    items = hc.block_instances(doc)
    out = hs.assign_item_codes(items)
    assert out["codes"][0]["code"] == "G-01" and out["codes"][0]["count"] == 2
    handles = hc.draw_texts(doc, hs.item_tag_prims(out))
    assert len(handles) == 2


def test_tr_sheets_and_screened_lighting_plan():
    reg = hs.build_register(hs.default_sheet_plan({"ceiling_details": ["quay bar"], "decorative_lights": True}))
    tr = [s for s in reg["sheets"] if s["prefix"] == "TR" and s["kind"] == "sheet"]
    assert [s["number"] for s in tr][:3] == ["TR-01", "TR-02", "TR-03"]
    den = hs.find_sheet(reg, "tr-den")
    assert den["views"][0]["screen_layers"] == hs.CEILING_LAYERS
    arr = hs.arrange_views([{**den["views"][0], "extents": [0, 0, 18000, 12000]}])
    assert arr["viewports"][0]["screen_layers"] == hs.CEILING_LAYERS
    doc = Doc()
    doc.Application = Obj(ZoomCenter=lambda pt, m: None)
    hc.create_layout(doc, den, arr)
    assert any("-VPLAYER _TR 70 A-CLNG,A-CLNG-PATT" in c for c in doc.sent)
    assert doc.vars["PLOTTRANSPARENCYOVERRIDE"] == 2


def test_light_dims_rows_and_columns():
    pts = [[0, 0], [1200, 10], [2400, 0], [0, 1500], [5000, 5000]]
    dims = hs.light_dims(pts)
    horiz = [d for d in dims if d["p1"][1] == d["p2"][1]]
    vert = [d for d in dims if d["p1"][0] == d["p2"][0]]
    assert len(horiz) == 2 and len(vert) == 1
    assert horiz[0]["p1"][0] == 0 and horiz[0]["p2"][0] == 1200
    assert all(d["layer"] == "A-ANNO-DIMS" for d in dims)
