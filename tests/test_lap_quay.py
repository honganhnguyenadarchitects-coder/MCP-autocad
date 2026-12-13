"""Tests for thu_vien_quay, lap_quay, lien_ket. So lieu gia (khong phai thu vien that)."""

import copy
import json

import pytest

from autocad_mcp import ke_hoach as kh
from autocad_mcp import lap_quay as lq
from autocad_mcp import lien_ket as lk
from autocad_mcp import thu_vien_quay as tv
from autocad_mcp.backends.ezdxf_backend import EzdxfBackend

CFG = {
    "don_vi": "mm",
    "sau": {"A": 600, "C": 700},
    "goc": 600,
    "mac_dinh": {"L": 4000, "W": 2200, "luong": "L1", "bo_tri": "auto", "loi_di": 900,
                 "khe_A": 1200, "khe_C": 300, "dot_max": 1000, "dot_min": 300,
                 "chon": {"tb": "TU", "pu": "PU", "sink": "BON"}},
    "module": {
        "THU": {"ten": "Thu ngan", "w": 600, "d": 600, "sw": 200, "loai": "pos"},
        "TU": {"ten": "Tu", "w": 500, "d": 600, "loai": "tb"},
        "PU": {"ten": "Pick up", "w": 700, "d": 600, "loai": "pu"},
        "POUR": {"ten": "Pour", "w": 1000, "d": 600, "loai": "pour"},
        "BON": {"ten": "Bon rua", "w": 800, "d": 700, "sw": 250, "loai": "sink"},
        "DA": {"ten": "Thung da", "w": 400, "d": 700, "loai": "td"},
        "BAN": {"ten": "Ban", "w": 1000, "d": 150, "loai": "bantop", "co_dan": True},
        "GHE": {"ten": "Ghe", "w": 300, "d": 300, "loai": "stools"},
    },
    "ma_luong": {"1": {"ten": "Thu", "module": ["THU"]}, "5": {"ten": "Da", "module": ["DA"]},
                 "6": {"ten": "PU", "module": ["PU"]}, "Pour": {"ten": "Pour", "module": ["POUR"]}},
    "luong": {"L1": ["1", "5", "6"], "L2": ["1", "Pour", "6"]},
    "xep": {"A": [{"ma": "1", "module": "THU"}, {"chon": "tb"}, {"ma": "6", "chon": "pu"},
                  {"ma": "Pour", "module": "POUR", "khi": "thang"}],
            "C": [{"chon": "sink", "bo_qua": "none"}, {"ma": "5", "module": "DA"}],
            "B": [{"ma": "Pour", "module": "POUR", "khi": "goc"}]},
    "goc_khi_co_ma": "Pour",
    "pour": {"loai": "pour", "ban": {"*": "BAN"}, "ban_sau": 150,
             "ghe": {"module": "GHE", "cach": 500, "sau": 300, "so": 2}},
    "block": {"mat_bang": "T_{key}_MB", "mat_dung": "T_{key}_MD", "goc_chen_mat_bang": "tren_trai",
              "layer": "QUAY-MODULE"},
    "mat_dung": {"cach_mat_bang": 2500, "cach_hang": 3000},
}


def _cfg(**over):
    c = copy.deepcopy(CFG)
    c.update(over)
    return c


def _rects(kq, tuyen=None):
    return [(i["key"], i["x"], i["y"], i["w"], i["h"]) for i in kq["items"]
            if tuyen is None or i["tuyen"] == tuyen]


# ---------------------------------------------------------------- thu vien


class TestThuVien:
    def test_cau_hinh_mau_hop_le(self):
        assert tv.kiem_cau_hinh(tv.CAU_HINH_MAU) == []
        assert tv.kiem_cau_hinh(CFG) == []

    def test_kiem_cau_hinh_bao_loi(self):
        c = _cfg(luong={"X": ["9"]})
        c["module"]["THU"]["w"] = 0
        loi = " | ".join(tv.kiem_cau_hinh(c))
        assert "module THU" in loi and "ma '9'" in loi

    def test_ten_block(self):
        assert tv.ten_block(CFG, "THU") == "T_THU_MB"
        assert tv.ten_block(CFG, "A.B", "mat_dung") == "T_A_B_MD"

    def test_tao_cau_hinh_tu_app2d(self):
        html = """
        const BASE = {
          ZZ:   {id:'1', name:'Thu', w:610, d:600, sw:120, k:'pos'},
          AA:   {id:'', name:'Ban co dan', w:900, d:150, k:'bantop', stretch:true},
          MM:   {id:'5', name:'Da', w:410, d:700, k:'td'}
        };
        banKeyOf=k=>(k==='PP')?'AA':'AB';
        const FCODE = {'1':{n:'Thu',k:['ZZ']}, '5':{n:'Da',k:['MM']}};
        const FLOWS = {};
        [['F1',['1','5']],['F2',['5','1']]].forEach(([f,c])=>{});
        const DA = 610, DC = 710, CORNER = 620;
        const DEF={L:4100,W:2300,flow:'F2',layout:'auto',tb:'ZZ',aisle:950,gapA:1500,gapC:250,fmax:1100,fmin:350,auto:true};
        add({key:'STOOLS',id:'',x:pa.x,y:-555,w:pa.w,h:333,line:'A',n:4});
        add({key:banKeyOf(pa.key),x:pa.x,y:pa.y-180,w:pa.w,h:180});
        let oy=W+1111; const base=oy+2222; oy+=3333; });
          titleBlock(P,R,oy);
        """
        c = tv.tao_cau_hinh_tu_app2d(html, "x.html")
        assert list(c["module"]) == ["ZZ", "AA", "MM"]  # giu nguyen thu tu
        assert c["module"]["ZZ"] == {"ten": "Thu", "w": 610, "d": 600, "loai": "pos", "ma": "1", "sw": 120}
        assert c["module"]["AA"]["co_dan"] is True
        assert c["luong"] == {"F1": ["1", "5"], "F2": ["5", "1"]}
        assert c["sau"] == {"A": 610, "C": 710} and c["goc"] == 620
        assert c["mac_dinh"]["luong"] == "F2" and c["mac_dinh"]["loi_di"] == 950
        assert c["mac_dinh"]["chon"] == {"tb": "ZZ"}
        assert c["pour"]["ban"] == {"PP": "AA", "*": "AB"}
        assert c["pour"]["ghe"] == {"module": "STOOLS", "cach": 555, "sau": 333, "so": 4}
        assert c["pour"]["ban_sau"] == 180
        assert c["mat_dung"] == {"cach_mat_bang": 3333, "cach_hang": 3333}

    def test_tao_cau_hinh_thieu_bang(self):
        with pytest.raises(ValueError):
            tv.tao_cau_hinh_tu_app2d("<html></html>")

    def test_doc_thu_vien_giu_thu_tu_va_bao_lech(self, tmp_path):
        lib = {"version": "1.0", "modules": [
            {"code": "B-2", "name": "Bon", "group": "SAU", "W": 805, "D": 700, "k2d": "BON", "lx": 200},
            {"code": "A-1", "name": "Thu", "group": "TRUOC", "W": 600, "D": 600, "k2d": "THU", "lx": None},
            {"code": "C-1", "name": "Ban", "group": "CO DAN", "W": 1, "D": 1, "k2d": "BAN", "prop": True},
        ]}
        p = tmp_path / "lib.json"
        p.write_text(json.dumps(lib), encoding="utf-8")
        out = tv.doc_thu_vien(str(p), CFG)
        assert [m["ma"] for m in out["module"]] == ["B-2", "A-1", "C-1"]
        assert out["nhom"] == ["SAU", "TRUOC", "CO DAN"]
        assert out["module"][0]["gian_dai"] is True and out["module"][1]["gian_dai"] is False
        assert out["lech_voi_cau_hinh"] == [
            {"ma": "B-2", "key_2d": "BON", "truong": "W", "thu_vien": 805, "cau_hinh": 800}]
        assert lib["modules"][0]["W"] == 805  # khong sua du lieu goc

    def test_doi_chieu_block(self):
        out = tv.doi_chieu_block(CFG, {"T_THU_MB": {"bbox": [0, -600, 600, 300]},
                                        "T_TU_MB": {"bbox": [0, -600, 520, 0]}})
        assert out == [{"block": "T_TU_MB", "w_cau_hinh": 500, "rong_do_duoc": 520}]


# ---------------------------------------------------------------- lap quay


class TestBoTri:
    def test_chia_dot(self):
        assert lq.chia_dot(2200, 300, 1000) == [734, 733, 733]
        assert lq.chia_dot(2409, 400, 1289) == [1205, 1204]
        assert lq.chia_dot(299, 300, 1000) == []
        assert sum(lq.chia_dot(5123, 400, 1289)) == 5123

    def test_trinh_tu_theo_luong(self):
        p = lq.thong_so(CFG)
        s = lq.trinh_tu(CFG, p, goc=False)
        assert [t["key"] for t in s["A"]] == ["THU", "TU", "PU"]
        assert [t["key"] for t in s["C"]] == ["BON", "DA"]
        p2 = lq.thong_so(CFG, {"luong": "L2", "chon": {"sink": "none"}})
        assert [t["key"] for t in lq.trinh_tu(CFG, p2, goc=False)["A"]] == ["THU", "TU", "PU", "POUR"]
        g = lq.trinh_tu(CFG, p2, goc=True)
        assert [t["key"] for t in g["A"]] == ["THU", "TU", "PU"]
        assert [t["key"] for t in g["B"]] == ["POUR"] and g["C"] == []

    def test_xep_thang(self):
        kq = lq.bo_tri(CFG)
        assert kq["ok"] and not kq["goc"]
        assert _rects(kq, "A") == [("THU", 0, 0, 600, 600), ("TU", 600, 0, 500, 600),
                                   ("PU", 1100, 0, 700, 600), ("FILL", 1800, 0, 734, 600),
                                   ("FILL", 2534, 0, 733, 600), ("FILL", 3267, 0, 733, 600)]
        assert _rects(kq, "C")[:2] == [("BON", 0, 1500, 800, 700), ("DA", 800, 1500, 400, 700)]
        assert kq["loi_di"] == 900
        assert kq["kiem_tra"][0]["muc"] == "dat"
        # THU (sw 200) doi dien BON (sw 250): 900 - 450
        assert kq["loi_di_mo_canh"] == 450

    def test_xep_goc_khi_co_pour(self):
        kq = lq.bo_tri(CFG, {"luong": "L2"})
        assert kq["ok"] and kq["goc"]
        assert kq["khe_A"] == 1200 and kq["sA"] == 400 and kq["min_L"] == 3300
        r = {(k, round(x), round(y)): (w, h) for k, x, y, w, h in _rects(kq)}
        assert r[("CORNER", 0, 0)] == (1000, 600)
        assert r[("THU", 2200, 0)] == (600, 600)
        assert r[("POUR", 0, 600)] == (600, 1000)
        assert r[("GHE", -500, 600)] == (300, 1000)
        assert r[("BAN", -150, 600)] == (150, 1000)
        assert r[("FILL", 0, 1600)] == (600, 600)
        # luong L2 khong co ma 5: tuyen C chi co BON, don ve phai; dot lap tu BON ve cot B
        assert r[("BON", 3200, 1500)] == (800, 700)
        assert r[("FILL", 2434, 1500)] == (766, 700)
        assert r[("FILL", 1667, 1500)] == (767, 700) and r[("FILL", 900, 1500)] == (767, 700)

    def test_loi_khi_qua_ngan(self):
        kq = lq.bo_tri(CFG, {"L": 1500, "W": 1800})
        assert not kq["ok"]
        txt = " | ".join(k["noi_dung"] for k in kq["kiem_tra"] if k["muc"] == "loi")
        assert "Tuyen A dai hon khu quay" in txt and "Loi di nho hon 900" in txt

    def test_nhap_tay_va_ma_sai(self):
        kq = lq.bo_tri(CFG, {"tuyen": {"A": "THU FILL:478 XYZ PU", "C": ["DA"], "B": []}})
        assert [k for k, *_ in _rects(kq, "A")][:3] == ["THU", "FILL", "PU"]
        assert _rects(kq, "A")[1] == ("FILL", 600, 0, 478, 600)
        assert any(k["gia_tri"] == "XYZ" for k in kq["kiem_tra"] if k["muc"] == "loi")

    def test_kich_thuoc_tay(self):
        kq = lq.bo_tri(CFG, {"kich_thuoc": {"TU": 550, "DA": 50}})
        assert _rects(kq, "A")[1] == ("TU", 600, 0, 550, 600)
        assert _rects(kq, "C")[1][3] == 400  # 50 nam ngoai 200..3000: bo qua

    def test_khong_sua_cau_hinh(self):
        c = _cfg()
        before = json.dumps(c, sort_keys=True)
        lq.bo_tri(c, {"luong": "L2", "kich_thuoc": {"TU": 550}})
        assert json.dumps(c, sort_keys=True) == before


class TestKeHoach:
    def test_ke_hoach_thang(self):
        out = lq.ke_hoach_tu_bo_tri(CFG, lq.bo_tri(CFG))
        plan = out["plan"]
        st = {s["name"]: s for s in plan["steps"]}
        assert list(st)[:5] == ["MB A1 THU", "MB A2 TU", "MB A3 PU", "MB C1 BON", "MB C2 DA"]
        assert (st["MB A2 TU"]["x"], st["MB A2 TU"]["y"], st["MB A2 TU"]["rotation"]) == (600, 0, 0)
        assert (st["MB C1 BON"]["x"], st["MB C1 BON"]["y"], st["MB C1 BON"]["rotation"]) == (800, -2200, 180)
        # mat dung: hang A o y = -(2200+2500), hang C them 3000, C nhin tu loi di
        assert (st["MD A2 TU"]["x"], st["MD A2 TU"]["y"]) == (600, -4700)
        assert (st["MD C1 BON"]["x"], st["MD C1 BON"]["y"]) == (3200, -7700)
        assert plan["modules"]["T_BON_MB"] == {"bbox": [0.0, -700.0, 800.0, 0.0]}
        assert {c["key"] for c in out["chua_ve"]} == {"FILL"}
        assert out["lien_ket"][0] == {"mat_bang": "MB A1 THU", "mat_dung": "MD A1 THU",
                                      "key": "THU", "tuyen": "A"}
        assert plan["gaps"][0] == {"name": "Loi di A1 THU - C1 BON", "a": "MB A1 THU",
                                   "b": "MB C1 BON", "axis": "y", "min_mm": 900}
        chk = kh.check_plan(plan)
        assert chk["ok"], chk["loi"]
        b = {x["name"]: x["bbox"] for x in chk["buoc"] if "bbox" in x}
        assert b["MB A1 THU"] == [0, -600, 600, 0]
        assert b["MB C1 BON"] == [0, -2200, 800, -1500]

    def test_ke_hoach_goc_xoay_cot_B(self):
        kq = lq.bo_tri(CFG, {"luong": "L2"})
        out = lq.ke_hoach_tu_bo_tri(CFG, kq)
        st = {s["name"]: s for s in out["plan"]["steps"]}
        assert (st["MB B1 POUR"]["x"], st["MB B1 POUR"]["y"], st["MB B1 POUR"]["rotation"]) == (0, -1600, 90)
        assert st["MD B1 POUR"]["y"] == -(2200 + 2500 + 6000) and st["MD B1 POUR"]["x"] == 600
        chk = kh.check_plan(out["plan"])
        assert chk["ok"], chk["loi"]
        b = {x["name"]: x["bbox"] for x in chk["buoc"] if "bbox" in x}
        assert b["MB B1 POUR"] == [0, -1600, 600, -600]
        assert {c["key"] for c in out["chua_ve"]} == {"CORNER", "GHE", "BAN", "FILL"}

    def test_goc_chen_khac_bi_tu_choi(self):
        c = _cfg()
        c["block"]["goc_chen_mat_bang"] = "duoi_trai"
        with pytest.raises(ValueError):
            lq.ke_hoach_tu_bo_tri(c, lq.bo_tri(c))

    def test_sua_spec_dung_bbox_do_duoc(self):
        plan = lq.ke_hoach_tu_bo_tri(CFG, lq.bo_tri(CFG))["plan"]
        spec = {"items": [{"name": "MB A1 THU", "block": "T_THU_MB", "bbox": [0, -600, 600, 0]}]}
        lq.sua_spec(spec, plan, {"T_THU_MB": {"bbox": [0, -600, 600, 266]}})
        assert spec["items"][0]["bbox"] == [0, -600, 600, 266]


# ---------------------------------------------------------------- ve + lien ket (ezdxf)


@pytest.fixture
async def backend():
    b = EzdxfBackend()
    assert (await b.initialize()).ok
    for key, m in CFG["module"].items():
        w, d = m["w"], m["d"]
        mb = b._doc.blocks.new(f"T_{key}_MB")
        mb.add_lwpolyline([(0, 0), (w, 0), (w, -d), (0, -d)], close=True)
        md = b._doc.blocks.new(f"T_{key}_MD")
        md.add_lwpolyline([(0, 0), (w, 0), (w, 900), (0, 900)], close=True)
    return b


class TestVeVaLienKet:
    async def test_ve_roi_lien_ket(self, backend):
        kq = lq.bo_tri(CFG)
        q = lq.ke_hoach_tu_bo_tri(CFG, kq)
        r = await kh.run_plan(backend, q["plan"])
        assert r["ok"], r["loi"]
        handles = {d["name"]: d["handle"] for d in r["da_ve"]}
        assert len(handles) == 10  # 5 mat bang + 5 mat dung
        out = await lk.ghi(backend, q["lien_ket"], handles)
        assert len(out["da_lien_ket"]) == 5 and out["bo_qua"] == []
        doc = backend._doc
        info = lk.doc_ezdxf(doc, handles["MB C1 BON"])
        assert info["vai"] == "MB" and info["key"] == "BON" and info["tuyen"] == "C"
        assert info["doi_tuong_kia"] == handles["MD C1 BON"]
        # khung = block mat dung BON (x 3200..4000, y -7700..-6800) + 300
        assert info["khung"] == [[2900, -8000], [4300, -6500]]
        assert info["hyperlink"][2] == "EHB_MD_MD_C1_BON"
        assert doc.views.has_entry("EHB_MD_MD_C1_BON")
        back = lk.doc_ezdxf(doc, handles["MD C1 BON"])
        assert back["vai"] == "MD" and back["doi_tuong_kia"] == handles["MB C1 BON"]
        # block thu vien khong bi sua: khong them ATTDEF
        assert not any(e.dxftype() == "ATTDEF" for e in doc.blocks["T_BON_MB"])

    async def test_lien_ket_thieu_handle_bi_bo_qua(self, backend):
        out = await lk.ghi(backend, [{"mat_bang": "X", "mat_dung": "Y", "key": "THU", "tuyen": "A"}], {})
        assert out["da_lien_ket"] == [] and out["bo_qua"][0]["cap"] == "X"

    async def test_ve_ban_ve_thieu_block_khong_ve_gi(self):
        b = EzdxfBackend()
        assert (await b.initialize()).ok
        q = lq.ke_hoach_tu_bo_tri(CFG, lq.bo_tri(CFG))
        r = await kh.run_plan(b, q["plan"])
        assert not r["ok"] and r["da_ve"] == []
        assert "khong co trong ban ve" in " ".join(e["loi"] for e in r["loi"])


class TestLisp:
    def test_lenh_lisp_can_ngoac(self):
        s = lk.LENH_LISP
        assert s.count("(") == s.count(")") and "c:EHBMD" in s and "EHB_LIENKET" in s

    def test_lisp_ghi(self):
        cap = lk.chuan_bi([{"mat_bang": "MB", "mat_dung": "MD", "key": "BON", "tuyen": "C"}],
                          {"MB": "2A", "MD": "2B"}, {"MB": [0, 0, 10, 10], "MD": [100, 0, 110, 10]})
        code = lk.lisp_ghi(cap)
        assert code.count("(") == code.count(")")
        assert '(ehb:lk "2A" "EHB|vai=MB|key=BON|tuyen=C" "2B" \'(-200.000 -300.000 0.0) ' \
               "'(410.000 310.000 0.0))" in code
        assert "regapp" in code
