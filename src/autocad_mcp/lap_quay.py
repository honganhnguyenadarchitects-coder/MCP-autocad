"""Lap quay tu dong — tu luong (flow) va kich thuoc khu quay ra vi tri tung module.

Chuyen nguyen cach xep cua app 2D bo tri quay (autoSeq, fillSegs, compute) sang Python:
  * xep thang: tuyen A (truoc) tu trai sang, tuyen C (sau) tu trai sang, phan con lai lap dot.
  * xep goc (khi luong co Pour): cot goc B ben trai, tuyen A don ve phai, chua khe vao quay.
Moi so lieu (kich thuoc, luong, thu tu xep) lay tu file cau hinh (xem thu_vien_quay).

Toa do ``bo_tri`` giong app 2D: truc y huong XUONG (0 = mep ngoai tuyen A, W = mep ngoai C).
``ke_hoach_tu_bo_tri`` doi sang toa do CAD (y huong len, y_cad = -y) va tao ke hoach cho
cong cu ke_hoach: chen block mat bang + mat dung, kiem chong lan va loi di truoc khi ve.
Dot di dong, goc dot go, ghe va ban pour CHUA ve (can quy uoc cua nguoi dung), chi liet ke.
"""

from __future__ import annotations

import math
import re
from typing import Any

from autocad_mcp.ke_hoach import placed_bbox
from autocad_mcp.thu_vien_quay import LOAI_KHONG_VE, kiem_cau_hinh, ten_block

GOC_XOAY = {"A": 0.0, "C": 180.0, "B": 90.0}


# ---------------------------------------------------------------- thong so


def thong_so(cfg: dict, p: dict | None = None) -> dict:
    """Gop thong so nguoi dung vao mac dinh cua cau hinh. kich_thuoc {KEY: w} doi be rong."""
    md = dict(cfg.get("mac_dinh") or {})
    out = {k: v for k, v in md.items() if k != "chon"}
    out["chon"] = dict(md.get("chon") or {})
    for k, v in (p or {}).items():
        if k == "chon":
            out["chon"].update(v or {})
        else:
            out[k] = v
    return out


def _w_module(cfg: dict, p: dict) -> dict[str, float]:
    w = {k: float(m["w"]) for k, m in (cfg.get("module") or {}).items()}
    for k, v in (p.get("kich_thuoc") or {}).items():  # giong applyDims: chi nhan 200..3000
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if k in w and 200 <= v <= 3000:
            w[k] = v
    return w


def chia_dot(dai: float, dot_min: float, dot_max: float) -> list[int]:
    """Chia phan con lai thanh cac dot bang nhau (fillSegs cua app 2D)."""
    if dai < dot_min:
        return []
    n = math.ceil(dai / dot_max)
    base = math.floor(dai / n)
    r = round(dai - base * n)
    return [base + (1 if i < r else 0) for i in range(n)]


def trinh_tu(cfg: dict, p: dict, goc: bool) -> dict[str, list[dict]]:
    """Danh sach module tung tuyen theo luong (autoSeq), dung thu tu trong cau hinh."""
    luong = (cfg.get("luong") or {}).get(p.get("luong"))
    if luong is None:
        raise ValueError(f"luong '{p.get('luong')}' khong co trong cau hinh")
    co = {str(m) for m in luong}
    out: dict[str, list[dict]] = {"A": [], "C": [], "B": []}
    for tuyen, o_list in (cfg.get("xep") or {}).items():
        for o in o_list or []:
            if "ma" in o and str(o["ma"]) not in co:
                continue
            if o.get("khi") == "thang" and goc or o.get("khi") == "goc" and not goc:
                continue
            key = (p.get("chon") or {}).get(o["chon"]) if "chon" in o else o.get("module")
            if not key or key == o.get("bo_qua"):
                continue
            out.setdefault(tuyen, []).append({"key": key})
    return out


def _doc_tuyen(ds: Any, cfg: dict) -> list[dict]:
    """Danh sach nhap tay: 'KEY' hoac 'FILL:478' (dot co dinh). 'FILL' tron = tu lap, bo qua."""
    if isinstance(ds, str):
        ds = [s for s in re.split(r"[,\s>→]+", ds) if s]
    out = []
    for raw in ds or []:
        s = str(raw).strip()
        m = re.fullmatch(r"(?i)(FILLK|FILL)[:=]?(\d+)?", s)
        if m:
            if m.group(2):
                out.append({"key": m.group(1).upper(), "dot": True, "w": float(m.group(2))})
            continue
        if s in (cfg.get("module") or {}):
            out.append({"key": s})
        else:
            out.append({"sai": s})
    return out


# ---------------------------------------------------------------- bo tri


def bo_tri(cfg: dict, p: dict | None = None) -> dict:
    """Tinh vi tri module (compute cua app 2D). Khong ve gi."""
    loi_cfg = kiem_cau_hinh(cfg)
    if loi_cfg:
        raise ValueError("cau hinh sai: " + "; ".join(loi_cfg))
    p = thong_so(cfg, p)
    mods = cfg["module"]
    wm = _w_module(cfg, p)
    DA, DC, CORNER = float(cfg["sau"]["A"]), float(cfg["sau"]["C"]), float(cfg["goc"])
    L, W = float(p["L"]), float(p["W"])
    loi_di_min = float(p.get("loi_di", 0))
    dmin, dmax = float(p.get("dot_min", 0)), float(p.get("dot_max", 1e9))
    ma_goc = cfg.get("goc_khi_co_ma", "Pour")
    luong = (cfg.get("luong") or {}).get(p.get("luong"))
    if luong is None:
        raise ValueError(f"luong '{p.get('luong')}' khong co trong cau hinh")
    co_pour = ma_goc in [str(m) for m in luong]
    bo = p.get("bo_tri", "auto")
    tay = p.get("tuyen")
    kiem: list[dict] = []
    du: list[str] = []
    items: list[dict] = []

    cg = co_pour if bo == "auto" else bo == "goc"
    if tay:
        S = {k: _doc_tuyen((tay or {}).get(k), cfg) for k in ("A", "C", "B")}
    else:
        S = trinh_tu(cfg, p, cg)
    for k in ("A", "C", "B"):
        S.setdefault(k, [])
        for t in S[k]:
            if "sai" in t:
                kiem.append({"muc": "loi", "noi_dung": "Khong nhan ra ma module", "gia_tri": t["sai"]})
        S[k] = [t for t in S[k] if "sai" not in t]
    goc = (co_pour if not tay else bool(S["B"])) if bo == "auto" else bo == "goc"

    def dai(t: dict) -> float:
        return float(t["w"]) if t.get("dot") else wm[t["key"]]

    lenA, lenC = sum(dai(t) for t in S["A"]), sum(dai(t) for t in S["C"])

    def put(t, ti, x, y, w, h, tuyen, huong):
        if t.get("dot"):
            o = {"key": t["key"], "ten": "Dot di dong", "loai": "fill", "dot": True, "co_dinh": True}
        else:
            m = mods[t["key"]]
            o = {"key": t["key"], "ten": m.get("ten", ""), "loai": m.get("loai", ""),
                 "dot": False, "co_dinh": True, "sw": float(m.get("sw") or 0)}
        o.update({"x": x, "y": y, "w": w, "h": h, "tuyen": tuyen, "huong": huong, "ti": ti})
        o.setdefault("sw", 200.0)
        items.append(o)
        return o

    def dot_tu(x, y, w, h, tuyen, huong):
        items.append({"key": "FILL", "ten": "Dot di dong", "loai": "fill", "dot": True,
                      "co_dinh": False, "sw": 200.0, "x": x, "y": y, "w": w, "h": h,
                      "tuyen": tuyen, "huong": huong, "ti": -1})

    pour = cfg.get("pour") or {}
    ghe = pour.get("ghe") or {}
    ban_sau = float(pour.get("ban_sau", 0))

    def ban_cua(key: str) -> str:
        b = pour.get("ban") or {}
        return b.get(key) or b.get("*") or ""

    def phu_kien(it: dict, doc: bool):
        if ghe.get("module"):
            g = {"key": ghe["module"], "ten": "Ghe bar", "loai": "stools", "dot": False,
                 "co_dinh": True, "sw": 0.0, "tuyen": it["tuyen"], "huong": it["huong"], "ti": -3,
                 "n": ghe.get("so")}
            if doc:
                g.update(x=-float(ghe["cach"]), y=it["y"], w=float(ghe["sau"]), h=it["h"])
            else:
                g.update(x=it["x"], y=-float(ghe["cach"]), w=it["w"], h=float(ghe["sau"]))
            items.append(g)
        bk = ban_cua(it["key"])
        if bk:
            b = {"key": bk, "ten": (mods.get(bk) or {}).get("ten", "Ban pour"), "loai": "bantop",
                 "dot": False, "co_dinh": False, "sw": 0.0, "tuyen": it["tuyen"],
                 "huong": it["huong"], "ti": -4}
            if doc:
                b.update(x=it["x"] - ban_sau, y=it["y"], w=ban_sau, h=it["h"])
            else:
                b.update(x=it["x"], y=it["y"] - ban_sau, w=it["w"], h=ban_sau)
            items.append(b)

    aisle = W - DA - DC
    khe_A = None
    sA = 0.0
    if not goc:
        x = 0.0
        for i, t in enumerate(S["A"]):
            w = dai(t)
            put(t, i, x, 0.0, w, DA, "A", "xuong")
            x += w
        pa = next((it for it in items if it["loai"] == pour.get("loai", "pour")
                   and it["tuyen"] == "A"), None)
        if pa:
            phu_kien(pa, doc=False)
        rA = L - x
        if rA < 0:
            kiem.append({"muc": "loi", "noi_dung": "Tuyen A dai hon khu quay",
                         "gia_tri": f"{round(-rA)} mm"})
        else:
            s = chia_dot(rA, dmin, dmax)
            for w in s:
                dot_tu(x, 0.0, float(w), DA, "A", "xuong")
                x += w
            if not s and rA > 0:
                du.append(f"A du {round(rA)} mm (nho hon dot toi thieu)")
        x = 0.0
        for i, t in enumerate(S["C"]):
            w = dai(t)
            put(t, i, x, W - DC, w, DC, "C", "len")
            x += w
        rC = L - x
        if rC < 0:
            kiem.append({"muc": "loi", "noi_dung": "Tuyen C dai hon khu quay",
                         "gia_tri": f"{round(-rC)} mm"})
        else:
            s = chia_dot(rC, dmin, dmax)
            for w in s:
                dot_tu(x, W - DC, float(w), DC, "C", "len")
                x += w
            if not s and rC > 0:
                du.append(f"C du {round(rC)} mm (nho hon dot toi thieu)")
        min_L = max(lenA, lenC)
    else:
        rA0 = L - CORNER - lenA
        sA = max(0.0, rA0 - float(p.get("khe_A", 0)))
        khe_A = rA0 - sA
        items.append({"key": "CORNER", "ten": "Goc dot go", "loai": "corner", "dot": False,
                      "co_dinh": False, "sw": 0.0, "x": 0.0, "y": 0.0, "w": CORNER + sA, "h": DA,
                      "tuyen": "A", "huong": "xuong", "ti": -1})
        x = L - lenA
        for i, t in enumerate(S["A"]):
            w = dai(t)
            put(t, i, x, 0.0, w, DA, "A", "xuong")
            x += w
        y = DA
        for i, t in enumerate(S["B"]):
            h = dai(t)
            put(t, i, 0.0, y, CORNER, h, "B", "phai")
            y += h
        pr = next((it for it in items if it["loai"] == pour.get("loai", "pour")
                   and it["tuyen"] == "B"), None)
        if pr:
            phu_kien(pr, doc=True)
        if y > W:
            kiem.append({"muc": "loi", "noi_dung": "Cot B dai hon chieu rong khu quay",
                         "gia_tri": f"{round(y)} / {round(W)} mm"})
        remB = W - y
        if remB > 0:
            s = chia_dot(remB, dmin, dmax)
            for h in s:
                dot_tu(0.0, y, CORNER, float(h), "B", "phai")
                y += h
            if not s:
                du.append(f"B du {round(remB)} mm")
        startC = L - lenC
        x = startC
        for i, t in enumerate(S["C"]):
            w = dai(t)
            put(t, i, x, W - DC, w, DC, "C", "len")
            x += w
        rC = startC - (CORNER + float(p.get("khe_C", 0)))
        if rC < 0:
            kiem.append({"muc": "loi", "noi_dung": "Tuyen C cham cot B", "gia_tri": f"{round(-rC)} mm"})
        else:
            s = chia_dot(rC, dmin, dmax)
            fx = startC
            for w in reversed(s):
                fx -= w
                dot_tu(fx, W - DC, float(w), DC, "C", "len")
            if not s and rC > 0:
                du.append(f"C du {round(rC)} mm")
        min_L = max(CORNER + loi_di_min + lenA, CORNER + lenC)
        if khe_A < loi_di_min:
            kiem.append({"muc": "loi", "noi_dung": "Khe ho tuyen A nho hon loi di toi thieu",
                         "gia_tri": f"{round(khe_A)} mm"})

    if L < min_L:
        kiem.append({"muc": "loi", "noi_dung": "Dai nho hon muc toi thieu cho luong nay",
                     "gia_tri": f"can >= {round(min_L)} mm"})
    else:
        kiem.append({"muc": "dat", "noi_dung": f"Chieu dai du (toi thieu {round(min_L)})",
                     "gia_tri": f"{round(L)} mm"})
    kiem.insert(0, {"muc": "dat", "noi_dung": "Loi di giua tuyen A va C", "gia_tri": f"{round(aisle)} mm"}
                if aisle >= loi_di_min else
                {"muc": "loi", "noi_dung": f"Loi di nho hon {round(loi_di_min)}",
                 "gia_tri": f"{round(aisle)} mm, can rong >= {round(loi_di_min + DA + DC)}"})
    IA = [i for i in items if i["tuyen"] == "A"]
    IC = [i for i in items if i["tuyen"] == "C"]
    clear, any_ = aisle, False
    for a in IA:
        if not a["sw"] or a["dot"]:
            continue
        for c in IC:
            if not c["sw"] or c["dot"]:
                continue
            if a["x"] < c["x"] + c["w"] and c["x"] < a["x"] + a["w"]:
                any_ = True
                clear = min(clear, aisle - a["sw"] - c["sw"])
    if not any_:
        ma = max([0.0] + [i["sw"] for i in IA if not i["dot"]])
        mc = max([0.0] + [i["sw"] for i in IC if not i["dot"]])
        clear = aisle - max(ma, mc)
    kiem.append({"muc": "dat" if clear >= 600 else "chu_y", "noi_dung": "Loi di khi mo canh cua",
                 "gia_tri": f"{round(clear)} mm"})
    nf = sum(1 for i in items if i["dot"] and not i["co_dinh"])
    kiem.append({"muc": "chu_y", "noi_dung": "Dot di dong lap cho trong", "gia_tri": f"{nf} dot"}
                if nf else {"muc": "dat", "noi_dung": "Khong can dot di dong", "gia_tri": ""})
    if khe_A is not None and khe_A >= loi_di_min:
        kiem.append({"muc": "dat", "noi_dung": "Khe ho tuyen A (loi vao)", "gia_tri": f"{round(khe_A)} mm"})
    for t in du:
        kiem.append({"muc": "chu_y", "noi_dung": t, "gia_tri": ""})
    return {"ok": not any(k["muc"] == "loi" for k in kiem), "items": items, "kiem_tra": kiem,
            "goc": goc, "loi_di": aisle, "khe_A": khe_A, "sA": sA, "L": L, "W": W,
            "min_L": min_L, "loi_di_mo_canh": clear, "thong_so": p,
            "trinh_tu": {k: [t["key"] if not t.get("dot") else f"{t['key']}:{t['w']:g}"
                             for t in v] for k, v in S.items()}}


# ---------------------------------------------------------------- ke hoach ve


def _ve_duoc(cfg: dict, it: dict) -> str | None:
    """None = ve duoc; con lai la ly do chua ve."""
    if it["dot"]:
        return "dot di dong co dan theo be rong; can quy uoc block dot cua nguoi dung"
    if it["loai"] in LOAI_KHONG_VE:
        return {"stools": "ghe bar sinh theo so ghe; chua co quy uoc",
                "bantop": "ban pour co dan; chua co quy uoc",
                "corner": "goc dot go co dan theo khe; chua co quy uoc"}.get(it["loai"], "chua ve")
    m = (cfg.get("module") or {}).get(it["key"])
    if m is None:
        return "module khong co trong cau hinh"
    if m.get("co_dan"):
        return "module co dan; chua co quy uoc keo gian"
    return None


def ke_hoach_tu_bo_tri(cfg: dict, kq: dict) -> dict:
    """Tao ke hoach cho ke_hoach (mat bang + mat dung) tu ket qua bo_tri."""
    blk = cfg.get("block") or {}
    if blk.get("goc_chen_mat_bang", "tren_trai") != "tren_trai":
        raise ValueError("chi ho tro goc_chen_mat_bang = tren_trai (nhu file DXF app 2D); "
                         "gui file CAD thu vien de them quy uoc khac")
    layer = blk.get("layer") or "QUAY-MODULE"
    md = cfg.get("mat_dung") or {}
    L, W = kq["L"], kq["W"]
    mods = cfg["module"]
    p = kq.get("thong_so") or {}
    wm = _w_module(cfg, p)

    steps: list[dict] = []
    modules: dict[str, dict] = {}
    chua_ve: list[dict] = []
    cap: list[dict] = []
    dem: dict[str, int] = {}
    ve: list[tuple[dict, str]] = []
    for it in kq["items"]:
        ly_do = _ve_duoc(cfg, it)
        if ly_do:
            chua_ve.append({k: it[k] for k in ("key", "tuyen", "x", "y", "w", "h")} | {"ly_do": ly_do})
            continue
        t = it["tuyen"]
        dem[t] = dem.get(t, 0) + 1
        ve.append((it, f"{t}{dem[t]} {it['key']}"))

    # mat bang: toa do app 2D (y xuong) -> CAD (y len), diem chen goc tren-trai cua block
    for it, ten in ve:
        t, x, y, w, h = it["tuyen"], it["x"], it["y"], it["w"], it["h"]
        rot = GOC_XOAY[t]
        ins = {"A": (x, -y), "C": (x + w, -(y + h)), "B": (x, -(y + h))}[t]
        name = ten_block(cfg, it["key"], "mat_bang")
        modules[name] = {"bbox": [0.0, -float(mods[it["key"]]["d"]), wm[it["key"]], 0.0]}
        steps.append({"name": f"MB {ten}", "op": "insert", "block": name, "x": ins[0],
                      "y": ins[1], "rotation": rot})

    # mat dung: moi tuyen mot hang duoi mat bang, nhin tu loi di, khong lat
    hang = [v for v in ("A", "C", "B") if v in ("A", "C") or any(i["tuyen"] == v for i in kq["items"])]
    for vi, v in enumerate(hang):
        base = -(W + float(md.get("cach_mat_bang", 0)) + float(md.get("cach_hang", 0)) * vi)
        for it, ten in ve:
            if it["tuyen"] != v:
                continue
            x0 = {"A": it["x"], "C": L - (it["x"] + it["w"]), "B": W - (it["y"] + it["h"])}[v]
            steps.append({"name": f"MD {ten}", "op": "insert",
                          "block": ten_block(cfg, it["key"], "mat_dung"),
                          "x": x0, "y": base, "rotation": 0.0})
            cap.append({"mat_bang": f"MB {ten}", "mat_dung": f"MD {ten}", "key": it["key"],
                        "tuyen": v})

    gaps = []
    va = [(it, ten) for it, ten in ve if it["tuyen"] == "A"]
    vc = [(it, ten) for it, ten in ve if it["tuyen"] == "C"]
    for a, ta in va:
        for c, tc in vc:
            if a["x"] < c["x"] + c["w"] and c["x"] < a["x"] + a["w"]:
                gaps.append({"name": f"Loi di {ta} - {tc}", "a": f"MB {ta}", "b": f"MB {tc}",
                             "axis": "y", "min_mm": float(p.get("loi_di", 0))})
                break

    plan = {"units": "mm", "no_labels": True, "allow_overlap": False, "allow_scale": False,
            "layer": layer, "modules": modules, "steps": steps, "gaps": gaps}
    return {"plan": plan, "chua_ve": chua_ve, "lien_ket": cap,
            "ghi_chu": ["Mat dung: chua biet chieu cao block, kich thuoc do tu ban ve khi co "
                        "(backend ezdxf tu do).",
                        "Mat bang: vi tri tinh theo be mat module (w x d); net canh cua mo co the "
                        "ra ngoai, doi_chieu_spec da tinh lai neu do duoc block."]}


def sua_spec(spec: dict, plan: dict, do_duoc: dict[str, dict]) -> dict:
    """Cho doi_chieu: dung bbox do duoc cua block (co ca net canh cua) thay cho be mat module."""
    by = {s["name"]: s for s in plan.get("steps") or []}
    for it in spec.get("items") or []:
        st = by.get(it.get("name"))
        bb = (do_duoc.get(it.get("block") or "") or {}).get("bbox")
        if st and bb:
            it["bbox"] = placed_bbox(bb, st["x"], st["y"], st.get("rotation", 0))
    return spec
