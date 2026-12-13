"""Thu vien module quay — doc kich thuoc module va quy tac luong tu du lieu cua nguoi dung.

Repo nay cong khai, nen KHONG ghi kich thuoc module hay quy tac rieng cua cong ty vao code.
Moi so lieu nam trong mot file cau hinh JSON nguoi dung giu rieng:

  * ``tao_cau_hinh_tu_app2d`` doc file HTML cua app 2D bo tri quay (bang BASE, FCODE, FLOWS,
    DEF, DA/DC/CORNER, banKeyOf) va tao cau hinh. Chi CHEP so lieu, khong sua, khong doi thu tu.
  * ``doc_thu_vien`` doc file JSON thu vien module (ma, ten, nhom, W, D, ...) giu nguyen thu tu
    va bao cho nao lech voi cau hinh (chi bao, khong tu sua).
  * ``ten_block`` dat ten block mat bang / mat dung theo mau trong cau hinh.

Cau hinh mau (``CAU_HINH_MAU``) chi dung so gia de minh hoa va de test.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

LOAI_KHONG_VE = ("stools", "bantop", "corner", "fill")

# Thu tu xep mac dinh, theo dung cach app 2D xep tu dong (autoSeq):
#   A: [2.2] [2.1] POS tu-banh [6: pick up] [Pour neu xep thang]
#   C: sink (tru 'none') [3] [4: sup] [5]
#   B: [Pour neu xep goc]
# "ma": chi them khi luong co ma nay. "chon": lay module nguoi dung chon (tb/pu/sup/sink).
XEP_THEO_APP2D: dict[str, list[dict]] = {
    "A": [{"ma": "2.2", "module": "ODB"}, {"ma": "2.1", "module": "ESP"},
          {"module": "POS"}, {"chon": "tb"}, {"ma": "6", "chon": "pu"},
          {"ma": "Pour", "module": "POUR", "khi": "thang"}],
    "C": [{"chon": "sink", "bo_qua": "none"}, {"ma": "3", "module": "MNN"},
          {"ma": "4", "chon": "sup"}, {"ma": "5", "module": "TD"}],
    "B": [{"ma": "Pour", "module": "POUR", "khi": "goc"}],
}

CAU_HINH_MAU: dict[str, Any] = {
    "ten": "Mau minh hoa (so gia, khong phai thu vien that)",
    "don_vi": "mm",
    "sau": {"A": 600, "C": 700},
    "goc": 600,
    "mac_dinh": {"L": 4000, "W": 2200, "luong": "L1", "bo_tri": "auto", "loi_di": 900,
                 "khe_A": 1200, "khe_C": 300, "dot_max": 1000, "dot_min": 300,
                 "chon": {"tb": "TU600", "sink": "none"}},
    "module": {
        "THU": {"ten": "Quay thu ngan", "w": 600, "d": 600, "sw": 200, "loai": "pos"},
        "TU600": {"ten": "Tu 600", "w": 600, "d": 600, "loai": "tb"},
        "BON": {"ten": "Bon rua", "w": 800, "d": 700, "sw": 250, "loai": "sink"},
        "DA": {"ten": "Thung da", "w": 400, "d": 700, "loai": "td"},
    },
    "ma_luong": {"1": {"ten": "Thu ngan", "module": ["THU"]},
                 "5": {"ten": "Thung da", "module": ["DA"]}},
    "luong": {"L1": ["1", "5"]},
    "xep": {"A": [{"ma": "1", "module": "THU"}, {"chon": "tb"}],
            "C": [{"chon": "sink", "bo_qua": "none"}, {"ma": "5", "module": "DA"}],
            "B": []},
    "goc_khi_co_ma": "Pour",
    "pour": {"loai": "pour", "ban": {"*": "BAN"}, "ban_sau": 150,
             "ghe": {"module": "GHE", "cach": 500, "sau": 300, "so": 2}},
    "block": {"mat_bang": "MAU_{key}_MB", "mat_dung": "MAU_{key}_MD",
              "goc_chen_mat_bang": "tren_trai", "layer": "QUAY-MODULE"},
    "mat_dung": {"cach_mat_bang": 2500, "cach_hang": 3000},
}

_HELP = (
    "cau_hinh: sau {A,C} = do sau tuyen truoc/sau; goc = rong cot goc; module {KEY: {ten,w,d,"
    "sw?,loai}} (w = chieu dai doc tuyen, d = sau); ma_luong {ma: {ten, module:[KEY...]}}; "
    "luong {ten: [ma...]}; xep {A/C/B: [o]} moi o la {module} hoac {chon: tb|pu|sup|sink}, "
    "them 'ma' de chi lay khi luong co ma do, 'khi': thang|goc; block.mat_bang / mat_dung = mau "
    "ten block ({key}); block.goc_chen_mat_bang = tren_trai (diem chen o goc trai, mat truoc "
    "huong xuong, nhu file DXF app 2D xuat). Tao tu app 2D: operation cau_hinh_tu_app2d."
)


def help_text() -> str:
    return _HELP


# ---------------------------------------------------------------- doc cau hinh


def doc_cau_hinh(src: Any) -> dict:
    """Nhan dict, chuoi JSON hoac duong dan file JSON."""
    if isinstance(src, dict):
        return copy.deepcopy(src)
    if isinstance(src, (str, Path)):
        s = str(src)
        if s.lstrip().startswith("{"):
            return json.loads(s)
        return json.loads(Path(s).read_text(encoding="utf-8"))
    raise ValueError("cau_hinh phai la object JSON hoac duong dan file .json")


def kiem_cau_hinh(cfg: dict) -> list[str]:
    """Tra danh sach loi (rong = dung)."""
    loi: list[str] = []
    if not isinstance(cfg, dict):
        return ["cau hinh phai la object JSON"]
    if str(cfg.get("don_vi", "mm")).lower() != "mm":
        loi.append("don_vi phai la mm")
    sau = cfg.get("sau") or {}
    for k in ("A", "C"):
        if not _so_duong(sau.get(k)):
            loi.append(f"thieu sau.{k} (do sau tuyen {k}, mm)")
    if not _so_duong(cfg.get("goc")):
        loi.append("thieu goc (rong cot goc, mm)")
    mods = cfg.get("module")
    if not isinstance(mods, dict) or not mods:
        loi.append("thieu module")
        mods = {}
    for key, m in mods.items():
        if not isinstance(m, dict) or not _so_duong(m.get("w")) or not _so_duong(m.get("d")):
            loi.append(f"module {key}: can w va d > 0")
    luong = cfg.get("luong") or {}
    ma_luong = cfg.get("ma_luong") or {}
    for ten, mas in luong.items():
        for ma in mas:
            if str(ma) not in ma_luong:
                loi.append(f"luong {ten}: ma '{ma}' khong co trong ma_luong")
    for tuyen, o_list in (cfg.get("xep") or {}).items():
        for o in o_list or []:
            if "module" in o and o["module"] not in mods:
                loi.append(f"xep {tuyen}: module '{o['module']}' khong co trong module")
    for ten, key in ((cfg.get("mac_dinh") or {}).get("chon") or {}).items():
        if key not in mods and key != "none":
            loi.append(f"mac_dinh.chon.{ten}: '{key}' khong co trong module")
    return loi


def _so_duong(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0


def ten_block(cfg: dict, key: str, kieu: str = "mat_bang") -> str:
    """Ten block theo mau, vd 'EHB_{key}_MB'. Ky tu la doi thanh '_' nhu app 2D."""
    mau = (cfg.get("block") or {}).get(kieu) or ("{key}_MB" if kieu == "mat_bang" else "{key}_MD")
    return mau.replace("{key}", re.sub(r"[^A-Za-z0-9_]", "_", str(key)))


# ---------------------------------------------------------------- app 2D -> cau hinh


def _js_val(raw: str) -> Any:
    raw = raw.strip()
    if raw.startswith("'") and raw.endswith("'"):
        return raw[1:-1]
    if raw in ("true", "false"):
        return raw == "true"
    try:
        f = float(raw)
    except ValueError:
        return raw
    return int(f) if f == int(f) else f


def _js_fields(body: str) -> dict[str, Any]:
    return {m.group(1): _js_val(m.group(2))
            for m in re.finditer(r"(\w+)\s*:\s*('[^']*'|-?[\d.]+|true|false)", body)}


def tao_cau_hinh_tu_app2d(html: str, nguon: str = "") -> dict:
    """Chep bang so lieu tu file HTML app 2D sang cau hinh. Khong sua so, giu nguyen thu tu."""
    def block_of(start: str) -> str:
        i = html.find(start)
        if i < 0:
            raise ValueError(f"khong tim thay '{start}' trong file app 2D")
        j = html.find("};", i)
        return html[i:j + 2]

    base = block_of("const BASE")
    module: dict[str, dict] = {}
    for m in re.finditer(r"^\s*([A-Z0-9_]+)\s*:\s*\{([^{}]*)\}", base, re.M):
        f = _js_fields(m.group(2))
        rec: dict[str, Any] = {"ten": f.get("name", ""), "w": f.get("w"), "d": f.get("d"),
                               "loai": f.get("k", "")}
        if f.get("id"):
            rec["ma"] = f["id"]
        if f.get("sw"):
            rec["sw"] = f["sw"]
        if f.get("stretch"):
            rec["co_dan"] = True
        module[m.group(1)] = rec

    fcode = block_of("const FCODE")
    ma_luong = {}
    for m in re.finditer(r"'([^']+)'\s*:\s*\{\s*n\s*:\s*'([^']*)'\s*,\s*k\s*:\s*\[([^\]]*)\]", fcode):
        ma_luong[m.group(1)] = {"ten": m.group(2), "module": re.findall(r"'([^']+)'", m.group(3))}

    i = html.find("const FLOWS")
    j = html.find(".forEach", i)
    luong = {m.group(1): re.findall(r"'([^']+)'", m.group(2))
             for m in re.finditer(r"\['(F\d+)'\s*,\s*\[([^\]]*)\]\]", html[i:j])}

    d = _js_fields(block_of("const DEF={"))
    hang = {k: int(v) for k, v in re.findall(r"\b(DA|DC|CORNER)\s*=\s*(\d+)", html)}
    for k in ("DA", "DC", "CORNER"):
        if k not in hang:
            raise ValueError(f"khong tim thay hang so {k} trong file app 2D")

    def so(pat: str, ten: str) -> list[int]:
        m = re.search(pat, html)
        if not m:
            raise ValueError(f"khong tim thay {ten} trong file app 2D")
        return [int(g) for g in m.groups()]

    ghe_cach, ghe_sau, ghe_so = so(r"key:'STOOLS'[^}]*?y:-(\d+)[^}]*?h:(\d+)[^}]*?n:(\d+)", "ghe bar")
    (ban_sau,) = so(r"y:pa\.y-(\d+)", "do sau ban pour")
    (oy0,) = so(r"let oy=W\+(\d+)", "vi tri mat dung")
    (base0,) = so(r"const base=oy\+(\d+)", "chan mat dung")
    (hang_md,) = so(r"oy\+=(\d+);\s*\}\);\s*titleBlock", "khoang cach hang mat dung")

    ban: dict[str, str] = {}
    mb = re.search(r"banKeyOf\s*=\s*k\s*=>\s*\(([^)]*)\)\s*\?\s*'(\w+)'\s*:\s*'(\w+)'", html)
    if mb:
        for k in re.findall(r"k===?'(\w+)'", mb.group(1)):
            ban[k] = mb.group(2)
        ban["*"] = mb.group(3)

    return {
        "ten": "Cau hinh quay tu app 2D",
        "nguon": nguon,
        "don_vi": "mm",
        "sau": {"A": hang["DA"], "C": hang["DC"]},
        "goc": hang["CORNER"],
        "mac_dinh": {"L": d.get("L"), "W": d.get("W"), "luong": d.get("flow"),
                     "bo_tri": {"corner": "goc", "straight": "thang"}.get(d.get("layout"), "auto"),
                     "loi_di": d.get("aisle"), "khe_A": d.get("gapA"), "khe_C": d.get("gapC"),
                     "dot_max": d.get("fmax"), "dot_min": d.get("fmin"),
                     "chon": {k: d[k] for k in ("tb", "pu", "sup", "sink") if k in d}},
        "module": module,
        "ma_luong": ma_luong,
        "luong": luong,
        "xep": copy.deepcopy(XEP_THEO_APP2D),
        "goc_khi_co_ma": "Pour",
        "pour": {"loai": "pour", "ban": ban, "ban_sau": ban_sau,
                 "ghe": {"module": "STOOLS", "cach": ghe_cach, "sau": ghe_sau, "so": ghe_so}},
        "block": {"mat_bang": "EHB_{key}_MB", "mat_dung": "EHB_{key}_MD",
                  "goc_chen_mat_bang": "tren_trai", "layer": "QUAY-MODULE"},
        "mat_dung": {"cach_mat_bang": oy0 + base0, "cach_hang": hang_md},
    }


# ---------------------------------------------------------------- thu vien JSON


def doc_thu_vien(src: Any, cau_hinh: dict | None = None) -> dict:
    """Doc file JSON thu vien module, giu nguyen thu tu. So sanh voi cau hinh neu co (chi bao)."""
    data = doc_cau_hinh(src)
    mods = data.get("modules") if isinstance(data, dict) else None
    if not isinstance(mods, list):
        raise ValueError("file thu vien can co danh sach 'modules'")
    out = []
    for i, m in enumerate(mods, start=1):
        if not isinstance(m, dict):
            continue
        out.append({"thu_tu": i, "ma": m.get("code"), "ten": m.get("name"), "nhom": m.get("group"),
                    "W": m.get("W"), "D": m.get("D"), "key_2d": m.get("k2d"),
                    "co_dan": bool(m.get("prop")), "gian_dai": m.get("lx") is not None,
                    "ghi_chu": m.get("note") or ""})
    lech = []
    if cau_hinh:
        cm = cau_hinh.get("module") or {}
        for m in out:
            k = m["key_2d"]
            if not k or k not in cm or m["co_dan"] or cm[k].get("co_dan"):
                continue
            for a, b in (("W", "w"), ("D", "d")):
                if m[a] is not None and cm[k].get(b) is not None and abs(m[a] - cm[k][b]) > 0.5:
                    lech.append({"ma": m["ma"], "key_2d": k, "truong": a,
                                 "thu_vien": m[a], "cau_hinh": cm[k][b]})
    nhom = []
    for m in out:
        if m["nhom"] not in nhom:
            nhom.append(m["nhom"])
    return {"phien_ban": data.get("version"), "so_module": len(out), "nhom": nhom,
            "module": out, "lech_voi_cau_hinh": lech}


def doi_chieu_block(cfg: dict, do_duoc: dict[str, dict]) -> list[dict]:
    """So be rong block mat bang do duoc (bbox) voi w trong cau hinh. Chi bao, khong sua."""
    out = []
    for key, m in (cfg.get("module") or {}).items():
        name = ten_block(cfg, key, "mat_bang")
        bb = (do_duoc.get(name) or {}).get("bbox")
        if not bb or m.get("co_dan"):
            continue
        rong = round(bb[2] - bb[0], 3)
        if abs(rong - float(m["w"])) > 1:
            out.append({"block": name, "w_cau_hinh": m["w"], "rong_do_duoc": rong})
    return out
