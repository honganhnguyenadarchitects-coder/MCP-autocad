"""Block dong doi mat bang / mat dung: danh sach, ten block, ma LISP."""

import json

import pytest

from autocad_mcp import block_dong as bd
from autocad_mcp.lisp_preflight import validate

CFG = {
    "block": {"mat_bang": "EHB_{key}_MB", "mat_dung": "EHB_{key}_MD"},
    "module": {
        "TU": {"ten": "Tu", "w": 600, "d": 800, "loai": "module"},
        "PU-1": {"ten": "Pu", "w": 1000, "d": 800, "loai": "module"},
        "GHE": {"ten": "Ghe", "w": 400, "d": 400, "loai": "stools"},
        "DAN": {"ten": "Dan", "w": 500, "d": 800, "loai": "module", "co_dan": True},
    },
}


def test_danh_sach_giu_thu_tu_va_bo_qua():
    kq = bd.danh_sach(CFG)
    assert [d["key"] for d in kq["ds"]] == ["TU", "PU-1"]
    assert kq["ds"][1] == {"key": "PU-1", "mat_bang": "EHB_PU_1_MB", "mat_dung": "EHB_PU_1_MD",
                           "dong": "EHB_PU_1_DB"}
    assert {b["key"] for b in kq["bo_qua"]} == {"GHE", "DAN"}


def test_danh_sach_theo_keys_va_key_la():
    kq = bd.danh_sach(CFG, ["PU-1", "TU", "KHONG"])
    assert [d["key"] for d in kq["ds"]] == ["PU-1", "TU"]
    assert kq["bo_qua"][0]["key"] == "KHONG"


def test_ten_block_dong_theo_cau_hinh():
    assert bd.ten_block_dong({"block": {"dong": "X_{key}_DYN"}}, "TU") == "X_TU_DYN"
    assert bd.ten_block_dong({}, "TU") == "TU_DB"
    assert bd.ten_block_dong({"block": {"mat_bang": "{key}"}}, "TU") == "TU_DB"


def test_khong_sua_cau_hinh():
    truoc = json.dumps(CFG, sort_keys=True)
    bd.danh_sach(CFG)
    assert json.dumps(CFG, sort_keys=True) == truoc


def _ngoac_can(code: str) -> bool:
    sau, trong, thoat = 0, False, False
    for ch in code:
        if trong:
            if thoat:
                thoat = False
            elif ch == "\\":
                thoat = True
            elif ch == '"':
                trong = False
            continue
        if ch == '"':
            trong = True
        elif ch == "(":
            sau += 1
        elif ch == ")":
            sau -= 1
            assert sau >= 0
    return sau == 0 and not trong


def test_lisp_hop_le():
    assert _ngoac_can(bd.LENH_LISP)
    validate(bd.LENH_LISP)
    for lenh in ("-BEDIT", "BPARAMETER", "-BVSTATE", "BVSHOW", "BSAVE", "BCLOSE"):
        assert lenh in bd.LENH_LISP
    assert "(defun c:BDON " in bd.LENH_LISP
    assert "EHBDB" not in bd.LENH_LISP
    # khong explode, khong xoa block goc
    assert "EXPLODE" not in bd.LENH_LISP.upper()
    assert "PURGE" not in bd.LENH_LISP.upper()


def test_lisp_chay():
    ds = bd.danh_sach(CFG)["ds"]
    code = bd.lisp_chay(ds)
    assert _ngoac_can(code)
    validate(code)
    assert code.startswith("(ehb:tao-ds (list (list \"EHB_TU_MB\" \"EHB_TU_MD\" \"EHB_TU_DB\")")
    assert code.endswith('"MAT BANG" "MAT DUNG")')
    code2 = bd.lisp_chay([{"mat_bang": 'A"B', "mat_dung": "C\\D", "dong": "E"}])
    assert _ngoac_can(code2)
    assert '"A\\"B"' in code2 and '"C\\\\D"' in code2


@pytest.mark.parametrize("payload", [
    '(("EHB_TU_DB" "da_tao" "") ("EHB_PU_1_DB" "thieu_block" "EHB_PU_1_MD"))',
    [["EHB_TU_DB", "da_tao", ""], ["EHB_PU_1_DB", "thieu_block", "EHB_PU_1_MD"]],
])
def test_doc_ket_qua(payload):
    kq = bd.doc_ket_qua(payload)
    assert [k["ket_qua"] for k in kq] == ["da_tao", "thieu_block"]
    assert kq[1]["chi_tiet"] == "EHB_PU_1_MD"
    assert kq[0]["y_nghia"] == bd.KET_QUA["da_tao"]


def test_kiem_ezdxf():
    ezdxf = pytest.importorskip("ezdxf")
    doc = ezdxf.new()
    doc.blocks.new("EHB_TU_DB")
    kq = bd.kiem_ezdxf(doc, ["EHB_TU_DB", "EHB_PU_1_DB"])
    assert [k["co"] for k in kq] == [True, False]
