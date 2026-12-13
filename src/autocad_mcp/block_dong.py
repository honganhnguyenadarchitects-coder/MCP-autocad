"""Block dong (dynamic block) doi mat bang <-> mat dung bang danh sach chon (Visibility).

Moi module co 2 block trong thu vien: mat bang (vd EHB_<KEY>_MB) va mat dung (EHB_<KEY>_MD).
Module nay tao them 1 block dong (vd EHB_<KEY>_DB) chua 2 block do long ben trong, co
thong so Visibility voi 2 trang thai "MAT BANG" va "MAT DUNG". Chon block -> bam mui ten
Visibility -> doi hinh chieu, giong cach trong video huong dan.

Nguyen tac:
- Khong sua, khong pha (explode) block MB/MD goc: chung chi duoc chen long vao block moi.
- Khong ghi de block dong da co: bao lai de nguoi dung quyet.
- Thu tu module giu nguyen theo cau hinh.

ezdxf va COM khong tao duoc thong so dong (Autodesk khong mo API cho viec nay), nen block
dong duoc dung bang cac lenh cua Block Editor (-BEDIT, BPARAMETER, -BVSTATE, BVSHOW,
BSAVE, BCLOSE) qua AutoLISP, chay trong AutoCAD (ban day du hoac LT 2024 tro len).
"""

from __future__ import annotations

from typing import Any

from autocad_mcp import thu_vien_quay as tv

TRANG_THAI = ("MAT BANG", "MAT DUNG")

LENH_LISP = r"""(defun ehb:xong ()
  (while (> (getvar "CMDACTIVE") 0) (command ""))
)
(defun ehb:la-dong (ten / b)
  (vl-load-com)
  (setq b (vl-catch-all-apply 'vla-item
            (list (vla-get-blocks (vla-get-activedocument (vlax-get-acad-object))) ten)))
  (and (not (vl-catch-all-error-p b))
       (= (vla-get-isdynamicblock b) :vlax-true))
)
(defun ehb:tao-db (mb md db ttb ttd / e1 e2 old)
  (cond
    ((not (tblsearch "BLOCK" mb)) (list db "thieu_block" mb))
    ((not (tblsearch "BLOCK" md)) (list db "thieu_block" md))
    ((tblsearch "BLOCK" db) (list db "da_co" (if (ehb:la-dong db) "dong" "thuong")))
    ((= (getvar "BLOCKEDITOR") 1) (list db "dang_mo_block_editor" ""))
    (t
      (entmake (list '(0 . "BLOCK") (cons 2 db) '(70 . 0) '(10 0.0 0.0 0.0)))
      (entmake '((0 . "ENDBLK")))
      (if (not (tblsearch "BLOCK" db))
        (list db "khong_tao_duoc" "")
        (progn
          (setq old (getvar "CMDECHO"))
          (setvar "CMDECHO" 0)
          (command "_.-BEDIT" db) (ehb:xong)
          (command "_.-INSERT" mb '(0.0 0.0 0.0) 1.0 1.0 0.0) (ehb:xong)
          (setq e1 (entlast))
          (command "_.-INSERT" md '(0.0 0.0 0.0) 1.0 1.0 0.0) (ehb:xong)
          (setq e2 (entlast))
          (command "_.BPARAMETER" "_V" '(0.0 0.0 0.0)) (ehb:xong)
          (command "_.-BVSTATE" "_N" ttb "_H") (ehb:xong)
          (command "_.BVSHOW" e1 "" "_C") (ehb:xong)
          (command "_.-BVSTATE" "_N" ttd "_H") (ehb:xong)
          (command "_.BVSHOW" e2 "" "_C") (ehb:xong)
          (command "_.-BVSTATE" "_S" ttb) (ehb:xong)
          (command "_.-BVSTATE" "_D" "VisibilityState0") (ehb:xong)
          (command "_.BSAVE") (ehb:xong)
          (command "_.BCLOSE") (ehb:xong)
          (if (= (getvar "BLOCKEDITOR") 1) (progn (command "_.BCLOSE" "_D") (ehb:xong)))
          (setvar "CMDECHO" old)
          (list db (if (ehb:la-dong db) "da_tao" "chua_thanh_dong") "")
        )
      )
    )
  )
)
(defun ehb:tao-ds (ds ttb ttd)
  (mapcar '(lambda (x) (ehb:tao-db (car x) (cadr x) (caddr x) ttb ttd)) ds)
)
(defun c:BDON ( / ten)
  (setq ten (getstring "\nTen block mat bang (vd EHB_TD_MB): "))
  (if (and ten (wcmatch (strcase ten) "*_MB"))
    (princ (ehb:tao-db ten
                       (strcat (substr ten 1 (- (strlen ten) 3)) "_MD")
                       (strcat (substr ten 1 (- (strlen ten) 3)) "_DB")
                       "MAT BANG" "MAT DUNG"))
    (princ "\nTen block phai ket thuc bang _MB.")
  )
  (princ)
)
(princ "\nLenh BDON: tao block dong doi mat bang / mat dung.")
(princ)
"""

KET_QUA = {
    "da_tao": "Da tao block dong.",
    "da_co": "Block dong da co san, khong ghi de.",
    "thieu_block": "Ban ve chua co block thu vien nay.",
    "khong_tao_duoc": "Khong tao duoc dinh nghia block.",
    "chua_thanh_dong": "Da chay lenh nhung block chua thanh block dong: can kiem tra trong AutoCAD.",
    "dang_mo_block_editor": "Block Editor dang mo: dong lai roi chay lai.",
}


def ten_block_dong(cfg: dict, key: str) -> str:
    """Ten block dong. Mac dinh doi duoi _MB cua mau mat bang thanh _DB."""
    blk = cfg.get("block") or {}
    if blk.get("dong"):
        return tv.ten_block({"block": {"dong": blk["dong"]}}, key, "dong")
    mb = tv.ten_block(cfg, key, "mat_bang")
    return mb[:-3] + "_DB" if mb.upper().endswith("_MB") else mb + "_DB"


def danh_sach(cfg: dict, keys: list[str] | None = None) -> dict[str, Any]:
    """Cac module can block dong, giu nguyen thu tu cau hinh (hoac thu tu keys truyen vao)."""
    mods = cfg.get("module") or {}
    chon = list(keys) if keys else list(mods)
    ds, bo_qua = [], []
    for k in chon:
        m = mods.get(k)
        if m is None:
            bo_qua.append({"key": k, "ly_do": "khong co trong cau hinh"})
            continue
        if m.get("loai") in tv.LOAI_KHONG_VE or m.get("co_dan"):
            bo_qua.append({"key": k, "ly_do": "loai chua ve (dot/goc/ghe/ban) hoac module co dan"})
            continue
        ds.append({"key": k, "mat_bang": tv.ten_block(cfg, k, "mat_bang"),
                   "mat_dung": tv.ten_block(cfg, k, "mat_dung"), "dong": ten_block_dong(cfg, k)})
    return {"ds": ds, "bo_qua": bo_qua}


def _chuoi(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def lisp_chay(ds: list[dict], trang_thai: tuple[str, str] = TRANG_THAI) -> str:
    """Bieu thuc LISP goi ehb:tao-ds cho danh sach (can nap LENH_LISP truoc)."""
    hang = " ".join(f"(list {_chuoi(d['mat_bang'])} {_chuoi(d['mat_dung'])} {_chuoi(d['dong'])})" for d in ds)
    return f"(ehb:tao-ds (list {hang}) {_chuoi(trang_thai[0])} {_chuoi(trang_thai[1])})"


def doc_ket_qua(payload: Any) -> list[dict]:
    """Doi ket qua LISP ((db trang_thai them) ...) thanh danh sach de doc. Chap nhan chuoi hoac list."""
    if isinstance(payload, str):
        import re

        nhom = re.findall(r'\(\s*"([^"]*)"\s+"([^"]*)"\s+"([^"]*)"\s*\)', payload)
    elif isinstance(payload, (list, tuple)):
        nhom = [tuple(x) + ("",) * (3 - len(x)) for x in payload if isinstance(x, (list, tuple))]
    else:
        nhom = []
    return [{"block": a, "ket_qua": b, "chi_tiet": c, "y_nghia": KET_QUA.get(b, b)} for a, b, c in nhom]


def kiem_com(backend, ten_list: list[str]) -> list[dict]:
    """Kiem block dong trong AutoCAD (backend com): co dinh nghia chua, co phai block dong khong."""
    out = []
    for ten in ten_list:
        try:
            b = backend._call(lambda t=ten: backend._doc.Blocks.Item(t))
            dong = bool(backend._call(lambda b=b: b.IsDynamicBlock))
            out.append({"block": ten, "co": True, "dong": dong})
        except Exception:
            out.append({"block": ten, "co": False, "dong": False})
    return out


def kiem_ezdxf(doc, ten_list: list[str]) -> list[dict]:
    """Ban ve mo bang ezdxf: chi biet block co hay chua (ezdxf khong doc duoc thong so dong)."""
    return [{"block": t, "co": t in doc.blocks, "dong": None} for t in ten_list]


def _so(v: float) -> str:
    return f"{float(v):.3f}"


def lisp_du_lieu_tv(ds: list[dict]) -> str:
    """Du lieu thu vien cho lenh BDONTV / BDONKT (lisp-code/bdon.lsp): (setq *EHB-TV-DS* '(...)).

    Moi phan tu ds: {"key", "ten", "goc_mb": (x, y), "goc_md": (x, y),
    "mb": [doi_tuong], "md": [doi_tuong]}, doi_tuong = {"handle", "loai", "x", "y", "block"}.
    "block": ten block can khop (chi chu ASCII), "*U" cho block dong (ten an danh), None = khong kiem.
    Giu nguyen thu tu ds va thu tu doi tuong; khong tu sap xep.
    """
    def dt(o: dict) -> str:
        ten = o.get("block")
        if ten is not None and not (ten == "*U" or str(ten).isascii()):
            raise ValueError(f"ten block khong phai ASCII: {ten!r}")
        return (f"({_chuoi(o['handle'])} {_chuoi(o['loai'])} {_so(o['x'])} {_so(o['y'])} "
                f"{_chuoi(ten) if ten is not None else 'nil'})")

    hang = []
    for d in ds:
        if not d.get("mb") or not d.get("md"):
            raise ValueError(f"module {d.get('key')!r} thieu doi tuong mat bang hoac mat dung")
        if not str(d["key"]).isascii() or not str(d.get("ten", "")).isascii():
            raise ValueError(f"key/ten module phai la chu ASCII: {d.get('key')!r}")
        hang.append(
            f"  ({_chuoi(d['key'])} {_chuoi(d.get('ten', d['key']))}"
            f" ({_so(d['goc_mb'][0])} {_so(d['goc_mb'][1])}) ({_so(d['goc_md'][0])} {_so(d['goc_md'][1])})\n"
            f"   ({' '.join(dt(o) for o in d['mb'])})\n"
            f"   ({' '.join(dt(o) for o in d['md'])}))"
        )
    return "(setq *EHB-TV-DS* '(\n" + "\n".join(hang) + "\n))\n"
