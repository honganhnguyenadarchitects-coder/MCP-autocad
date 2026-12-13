"""Lien ket block mat bang <-> mat dung, KHONG sua dinh nghia block thu vien.

Moi cap (block mat bang, block mat dung cung module) duoc ghi tren chinh 2 doi tuong INSERT:
  * XData ung dung ``EHB_LIENKET``: thong tin (vai, key, tuyen), handle doi tuong ben kia
    (1005) va 2 goc khung nhin quanh doi tuong ben kia (1010, 1010).
  * Mot view co ten quanh doi tuong ben kia, va hyperlink tro toi view do (Ctrl+click trong
    AutoCAD). Hyperlink can thu tren AutoCAD that; lenh EHBMD ben duoi luon dung duoc.
  * Lenh LISP ``EHBMD``: chon 1 block mat bang hoac mat dung -> zoom sang block ben kia va
    chon san no.

Cach khac (chua lam, cho bo CAD cua nguoi dung): block dong co Visibility State de doi giua
hinh chieu bang / dung trong cung 1 block, nhu video "Dynamic Block" ma nguoi dung gui.
"""

from __future__ import annotations

from typing import Any

APP = "EHB_LIENKET"
LE_KHUNG = 300.0  # mm de quanh doi tuong khi zoom

LENH_LISP = r"""(defun c:EHBMD ( / s x pts h e)
  (setq s (entsel "\nChon block mat bang hoac mat dung: "))
  (if s
    (progn
      (setq x (assoc -3 (entget (car s) '("EHB_LIENKET"))))
      (if x
        (progn
          (setq x (cdr (cadr x)))
          (setq pts (mapcar 'cdr (vl-remove-if-not '(lambda (g) (= (car g) 1010)) x)))
          (setq h (cdr (assoc 1005 x)))
          (command "_.ZOOM" "_W" (car pts) (cadr pts))
          (if (setq e (handent h)) (sssetfirst nil (ssadd e)))
        )
        (princ "\nBlock nay chua co lien ket mat bang - mat dung.")
      )
    )
  )
  (princ)
)
(princ "\nLenh EHBMD: chon block de nhay sang mat dung / mat bang.")
(princ)
"""


def khung(bbox: list[float], le: float = LE_KHUNG) -> tuple[list[float], list[float]]:
    return [bbox[0] - le, bbox[1] - le, 0.0], [bbox[2] + le, bbox[3] + le, 0.0]


def ten_view(vai: str, ten_buoc: str) -> str:
    s = "".join(ch if ch.isalnum() else "_" for ch in ten_buoc)
    return f"EHB_{vai}_{s}"[:255]


def _thong_tin(vai: str, cap: dict) -> str:
    return f"EHB|vai={vai}|key={cap.get('key', '')}|tuyen={cap.get('tuyen', '')}"


def chuan_bi(cap_list: list[dict], handles: dict[str, str], bbox: dict[str, list[float]]) -> list[dict]:
    """Ghep handle + bbox thuc te cho tung cap. Bo qua cap thieu du lieu (bao lai)."""
    out = []
    for c in cap_list:
        mb, md = c["mat_bang"], c["mat_dung"]
        hb, hd = handles.get(mb), handles.get(md)
        bb, bd = bbox.get(mb), bbox.get(md)
        out.append({**c, "h_mat_bang": hb, "h_mat_dung": hd, "bbox_mat_bang": bb,
                    "bbox_mat_dung": bd, "du": bool(hb and hd and bb and bd)})
    return out


# ---------------------------------------------------------------- ezdxf


def bbox_ezdxf(doc, handle: str) -> list[float] | None:
    from ezdxf import bbox

    e = doc.entitydb.get(handle)
    if e is None:
        return None
    ext = bbox.extents([e])
    if not ext.has_data:
        return None
    return [ext.extmin.x, ext.extmin.y, ext.extmax.x, ext.extmax.y]


def _view_ezdxf(doc, name: str, bbox: list[float]) -> None:
    attrs = {"center": ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2),
             "width": bbox[2] - bbox[0] + 2 * LE_KHUNG, "height": bbox[3] - bbox[1] + 2 * LE_KHUNG}
    if doc.views.has_entry(name):
        v = doc.views.get(name)
        for k, val in attrs.items():
            v.dxf.set(k, val)
    else:
        doc.views.new(name, dxfattribs=attrs)


def ghi_ezdxf(doc, cap: list[dict]) -> dict:
    if not doc.appids.has_entry(APP):
        doc.appids.new(APP)
    xong, bo = [], []
    for c in cap:
        if not c.get("du"):
            bo.append({"cap": c["mat_bang"], "ly_do": "thieu handle hoac kich thuoc"})
            continue
        for vai, h, h2, bb2, ten2 in (
                ("MB", c["h_mat_bang"], c["h_mat_dung"], c["bbox_mat_dung"], c["mat_dung"]),
                ("MD", c["h_mat_dung"], c["h_mat_bang"], c["bbox_mat_bang"], c["mat_bang"])):
            e = doc.entitydb.get(h)
            p1, p2 = khung(bb2)
            e.set_xdata(APP, [(1000, _thong_tin(vai, c)), (1005, h2), (1010, p1), (1010, p2)])
            vname = ten_view("MD" if vai == "MB" else "MB", ten2)
            _view_ezdxf(doc, vname, bb2)
            e.set_hyperlink("", ("Mat dung " if vai == "MB" else "Mat bang ") + str(c.get("key", "")),
                            vname)
        xong.append(c["mat_bang"])
    return {"da_lien_ket": xong, "bo_qua": bo}


def doc_ezdxf(doc, handle: str) -> dict | None:
    e = doc.entitydb.get(handle)
    if e is None or not e.has_xdata(APP):
        return None
    tags = e.get_xdata(APP)
    info = next((t.value for t in tags if t.code == 1000), "")
    doi = next((t.value for t in tags if t.code == 1005), None)
    pts = [list(t.value)[:2] for t in tags if t.code == 1010]
    d = dict(kv.split("=", 1) for kv in info.split("|")[1:] if "=" in kv)
    return {"vai": d.get("vai"), "key": d.get("key"), "tuyen": d.get("tuyen"), "doi_tuong_kia": doi,
            "khung": pts, "hyperlink": e.get_hyperlink()}


# ---------------------------------------------------------------- COM


def ghi_com(backend, cap: list[dict]) -> dict:
    """Ghi lien ket qua COM (AutoCAD that). Tung buoc co the loi rieng -> bao trong canh_bao."""
    import pythoncom
    import win32com.client

    def arr(vt, vals):
        return win32com.client.VARIANT(pythoncom.VT_ARRAY | vt, vals)

    doc = backend._doc
    call = backend._call
    try:
        call(lambda: doc.RegisteredApplications.Add(APP))
    except Exception:
        pass
    xong, bo, canh_bao = [], [], []
    for c in cap:
        if not c.get("du"):
            bo.append({"cap": c["mat_bang"], "ly_do": "thieu handle hoac kich thuoc"})
            continue
        try:
            for vai, h, h2, bb2, ten2 in (
                    ("MB", c["h_mat_bang"], c["h_mat_dung"], c["bbox_mat_dung"], c["mat_dung"]),
                    ("MD", c["h_mat_dung"], c["h_mat_bang"], c["bbox_mat_bang"], c["mat_bang"])):
                obj = call(lambda h=h: doc.HandleToObject(h))
                p1, p2 = khung(bb2)
                types = arr(pythoncom.VT_I2, [1001, 1000, 1005, 1010, 1010])
                vals = arr(pythoncom.VT_VARIANT, [APP, _thong_tin(vai, c), h2,
                                                  arr(pythoncom.VT_R8, p1), arr(pythoncom.VT_R8, p2)])
                call(lambda o=obj: o.SetXData(types, vals))
                vname = ten_view("MD" if vai == "MB" else "MB", ten2)
                try:
                    v = call(lambda n=vname: doc.Views.Add(n))
                    cx, cy = (bb2[0] + bb2[2]) / 2, (bb2[1] + bb2[3]) / 2
                    call(lambda v=v: setattr(v, "Center", arr(pythoncom.VT_R8, [cx, cy])))
                    call(lambda v=v: setattr(v, "Width", bb2[2] - bb2[0] + 2 * LE_KHUNG))
                    call(lambda v=v: setattr(v, "Height", bb2[3] - bb2[1] + 2 * LE_KHUNG))
                    desc = ("Mat dung " if vai == "MB" else "Mat bang ") + str(c.get("key", ""))
                    call(lambda o=obj, d=desc, n=vname: o.Hyperlinks.Add("", d, n))
                except Exception as e:  # noqa: BLE001 - view/hyperlink are extras; xdata is what EHBMD uses
                    canh_bao.append({"cap": c["mat_bang"], "canh_bao": f"view/hyperlink: {e}"})
            xong.append(c["mat_bang"])
        except Exception as e:  # noqa: BLE001
            bo.append({"cap": c["mat_bang"], "ly_do": str(e)})
    return {"da_lien_ket": xong, "bo_qua": bo, "canh_bao": canh_bao}


def bbox_com(backend, handle: str) -> list[float] | None:
    try:
        obj = backend._call(lambda: backend._doc.HandleToObject(handle))
        mn, mx = backend._call(lambda: obj.GetBoundingBox())
        return [mn[0], mn[1], mx[0], mx[1]]
    except Exception:
        return None


# ---------------------------------------------------------------- LISP (file_ipc)


def _lisp_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _lisp_pt(p: list[float]) -> str:
    return f"'({p[0]:.3f} {p[1]:.3f} 0.0)"


def lisp_ghi(cap: list[dict]) -> str:
    """Ma LISP ghi XData cho cac cap (dung khi backend la file_ipc)."""
    out = [f'(if (not (tblsearch "APPID" {_lisp_str(APP)})) (regapp {_lisp_str(APP)}))',
           "(defun ehb:lk (h info doi p1 p2 / e)",
           "  (if (setq e (handent h))",
           f"    (entmod (append (entget e) (list (list -3 (list {_lisp_str(APP)} (cons 1000 info)"
           " (cons 1005 doi) (cons 1010 p1) (cons 1010 p2)))))))",
           ")"]
    for c in cap:
        if not c.get("du"):
            continue
        for vai, h, h2, bb2 in (("MB", c["h_mat_bang"], c["h_mat_dung"], c["bbox_mat_dung"]),
                                ("MD", c["h_mat_dung"], c["h_mat_bang"], c["bbox_mat_bang"])):
            p1, p2 = khung(bb2)
            out.append(f"(ehb:lk {_lisp_str(h)} {_lisp_str(_thong_tin(vai, c))} {_lisp_str(h2)} "
                       f"{_lisp_pt(p1)} {_lisp_pt(p2)})")
    out.append("(princ)")
    return "\n".join(out)


# ---------------------------------------------------------------- chung


async def ghi(backend, cap_list: list[dict], handles: dict[str, str],
              bbox_du_kien: dict[str, list[float]] | None = None) -> dict:
    """Ghi lien ket bang backend dang dung. bbox lay tu doi tuong that trong ban ve
    (file_ipc: dung bbox du kien tu ke hoach)."""
    name = getattr(backend, "name", "")
    bbox: dict[str, list[float]] = {}
    for c in cap_list:
        for k in ("mat_bang", "mat_dung"):
            h = handles.get(c[k])
            if not h:
                continue
            if name == "ezdxf":
                bb = bbox_ezdxf(backend._doc, h)
            elif name == "com":
                bb = bbox_com(backend, h)
            else:
                bb = (bbox_du_kien or {}).get(c[k])
            if bb:
                bbox[c[k]] = bb
    cap = chuan_bi(cap_list, handles, bbox)
    if name == "ezdxf":
        out = ghi_ezdxf(backend._doc, cap)
    elif name == "com":
        out = ghi_com(backend, cap)
    else:
        code = lisp_ghi(cap)
        r = await backend.execute_lisp(code)
        out = {"da_lien_ket": [c["mat_bang"] for c in cap if c["du"]] if r.ok else [],
               "bo_qua": [{"cap": c["mat_bang"], "ly_do": "thieu handle hoac kich thuoc"}
                          for c in cap if not c["du"]],
               "lisp_ok": r.ok, "loi": None if r.ok else r.error}
    out["lenh"] = "Nap lenh EHBMD (operation lenh_lisp) roi go EHBMD, chon block de nhay sang ben kia."
    return out


def tom_tat(x: Any) -> str:
    n = len((x or {}).get("da_lien_ket") or [])
    b = len((x or {}).get("bo_qua") or [])
    return f"Da lien ket {n} cap mat bang - mat dung" + (f", bo qua {b} cap" if b else "") + "."
