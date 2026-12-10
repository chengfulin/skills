#!/usr/bin/env python3
"""查詢國道 1/2/3/5 號 CMS（資訊可變標誌）即時訊息，依位置或路段篩選。

資料來源：高公局交通資料庫 https://tisvcloud.freeway.gov.tw/history/motc20/（免金鑰）。
只用標準函式庫；輸出 JSON（stdout）。用法見 `--help` 與各子命令的 `--help`。
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = os.environ.get("FREEWAY_CMS_BASE_URL", "https://tisvcloud.freeway.gov.tw/history/motc20/")
NS = "{http://traffic.transportdata.tw/standard/traffic/schema/}"
STATIC_TTL = 86400
LIVE_TTL = 60
STALE_AFTER = 600  # 即時資料超過這個秒數視為過期
MAX_BYTES = 8 * 1024 * 1024

# RoadID → (國道編號, 是否高架)。國 1 的汐五／五楊高架與平面共用里程。
ROADS = {
    "000010": ("1", False),
    "00001A": ("1", True),
    "00001B": ("1", True),
    "000020": ("2", False),
    "000030": ("3", False),
    "000050": ("5", False),
}
ROAD_NAMES = {"000020": "國道2號", "000030": "國道3號", "000050": "國道5號"}  # 排除同 RoadID 的聯絡道
# 里程遞增方向：南北向國道由北往南、東西向由西往東。
INC_DIR = {"1": "S", "2": "E", "3": "S", "5": "S"}
DEC_DIR = {"1": "N", "2": "W", "3": "N", "5": "N"}
DIR_ZH = {"N": "北向", "S": "南向", "E": "東向", "W": "西向"}
ZH_DIR = {"北": "N", "南": "S", "東": "E", "西": "W"}

CATEGORY_ZH = {
    "incident": "事故／障礙",
    "congestion": "壅塞",
    "work": "施工／封閉／管制",
    "weather": "天候",
    "travel_time": "旅行時間",
    "advisory": "宣導",
}


class UserError(Exception):
    pass


# ---------- 下載與快取 ----------

def cache_dir() -> Path:
    root = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    d = Path(root) / "freeway-cms"
    try:
        d.mkdir(parents=True, exist_ok=True)
        if not os.access(d, os.W_OK):
            raise PermissionError(str(d))
    except OSError:  # 家目錄不可寫（沙箱等）時改用系統暫存目錄
        d = Path(tempfile.gettempdir()) / "freeway-cms"
        d.mkdir(parents=True, exist_ok=True)
    return d


def fetch(name: str, ttl: int, refresh: bool = False) -> tuple[bytes, bool]:
    """回傳 (內容, 是否為下載失敗後沿用的舊快取)。"""
    path = cache_dir() / f"{name}.xml"
    if not refresh and path.exists() and time.time() - path.stat().st_mtime < ttl:
        return path.read_bytes(), False
    try:
        req = urllib.request.Request(
            BASE_URL + f"{name}.xml",
            headers={"Accept-Encoding": "gzip", "User-Agent": "freeway-cms-skill"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read(MAX_BYTES + 1)
            if resp.headers.get("Content-Encoding") == "gzip" or data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
        if len(data) > MAX_BYTES or b"<!DOCTYPE" in data[:2000]:
            raise ValueError("回應內容不符預期")
        ET.fromstring(data)  # 壞檔不寫入快取
        try:
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        except OSError:  # 快取寫不進去不影響這次查詢
            pass
        return data, False
    except Exception as exc:  # noqa: BLE001 — 任何失敗都退回舊快取
        if path.exists():
            return path.read_bytes(), True
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, PermissionError) or (isinstance(exc, OSError) and not isinstance(exc, urllib.error.URLError)):
            raise UserError(
                f"無法下載 {name}.xml：網路或檔案存取被執行環境（權限／沙箱）阻擋（{exc}）。"
                "請允許此指令連線到資料來源後重試。"
            ) from exc
        raise UserError(
            f"無法下載 {name}.xml（{exc}）。此資料來源可能拒絕台灣以外或雲端主機的連線，"
            "請在使用者自己的電腦／台灣網路執行。"
        ) from exc


def parse_mile(s: str | None) -> float | None:
    m = re.match(r"\s*(\d+)K\+(\d+)", s or "")
    return int(m.group(1)) + int(m.group(2)) / 1000 if m else None


def road_of(elem) -> tuple[str, bool] | None:
    rid = elem.findtext(NS + "RoadID") or ""
    if rid not in ROADS:
        return None
    if rid in ROAD_NAMES and (elem.findtext(NS + "RoadName") or "") != ROAD_NAMES[rid]:
        return None
    return ROADS[rid]


def norm_text(s: str | None) -> str:
    s = unicodedata.normalize("NFKC", s or "").replace("(圖)", " ")
    return re.sub(r"\s+", " ", s).strip()


# ---------- 靜態資料 ----------

def load_boards(refresh: bool) -> dict[str, dict]:
    root = ET.fromstring(fetch("CMS", STATIC_TTL, refresh)[0])
    boards = {}
    for e in root.iter(NS + "CMS"):
        road = road_of(e)
        cid = e.findtext(NS + "CMSID") or ""
        km = parse_mile(e.findtext(NS + "LocationMile"))
        if not road or not cid or km is None:
            continue
        d = e.findtext(NS + "RoadDirection") or ""
        try:
            lat, lon = float(e.findtext(NS + "PositionLat")), float(e.findtext(NS + "PositionLon"))
        except (TypeError, ValueError):
            lat = lon = 0.0
        boards[cid] = {
            "id": cid,
            "road": road[0],
            "elevated": road[1] or cid.endswith("-高架"),
            "dir": d if d in DIR_ZH else None,
            "km": km,
            # 主線看板的 CMSID 里程後接 -M；其餘為入口、匝道、地方道路上的看板
            "mainline": bool(re.match(r"CMS-N\d+H?-[NSEW]-[\d.]+-M(?!\()", cid)),
            "lat": lat,
            "lon": lon,
            "section": "–".join(
                filter(None, (e.findtext(f"{NS}RoadSection/{NS}{k}") for k in ("Start", "End")))
            ),
        }
    return boards


def load_places(refresh: bool) -> dict[str, dict[str, float]]:
    """{國道編號: {交流道／端點名稱: 里程}}，取自 Section.xml 的路段起迄。"""
    root = ET.fromstring(fetch("Section", STATIC_TTL, refresh)[0])
    places: dict[str, dict[str, float]] = {r: {} for r in INC_DIR}
    for e in root.iter(NS + "Section"):
        road = road_of(e)
        if not road or road[1]:
            continue
        for name_tag, km_tag in (("Start", "StartKM"), ("End", "EndKM")):
            name = (e.findtext(f"{NS}RoadSection/{NS}{name_tag}") or "").strip()
            km = parse_mile(e.findtext(f"{NS}SectionMile/{NS}{km_tag}"))
            if name and km is not None:
                places[road[0]].setdefault(name, km)
    return places


def load_polylines(boards: dict[str, dict], refresh: bool) -> list[dict]:
    """以 VD 偵測器與主線 CMS 的座標＋里程為錨點，每條國道每方向（平面／高架分開）一條折線。"""
    groups: dict[tuple, list] = {}
    root = ET.fromstring(fetch("VD", STATIC_TTL, refresh)[0])
    for e in root.iter(NS + "VD"):
        road = road_of(e)
        m = re.match(r"VD-N\d+H?-([NSEW])-[\d.]+-M", e.findtext(NS + "VDID") or "")
        km = parse_mile(e.findtext(NS + "LocationMile"))
        if not road or not m or km is None:
            continue
        try:
            lat, lon = float(e.findtext(NS + "PositionLat")), float(e.findtext(NS + "PositionLon"))
        except (TypeError, ValueError):
            continue
        groups.setdefault((road[0], road[1], m.group(1)), []).append((km, lat, lon))
    for b in boards.values():
        if b["mainline"] and b["dir"]:
            groups.setdefault((b["road"], b["elevated"], b["dir"]), []).append((b["km"], b["lat"], b["lon"]))

    lines = []
    for (road, elevated, d), pts in groups.items():
        pts = sorted({p for p in pts if 21 < p[1] < 26.5 and 119 < p[2] < 123})
        # 剔除座標明顯錯置的錨點：與前後錨點的直線距離都遠大於里程差
        good = []
        for i, p in enumerate(pts):
            def bad(q):
                return dist_m(p[1], p[2], q[1], q[2]) > abs(p[0] - q[0]) * 1500 + 300
            nb = [q for q in (pts[i - 1] if i else None, pts[i + 1] if i + 1 < len(pts) else None) if q]
            if nb and all(bad(q) for q in nb):
                continue
            good.append(p)
        if len(good) >= 2:
            lines.append({"road": road, "elevated": elevated, "dir": d, "pts": good})
    return lines


# ---------- 幾何 ----------

def dist_m(lat1, lon1, lat2, lon2) -> float:
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    y = math.radians(lat2 - lat1)
    return math.hypot(x, y) * 6371000


def project(line: dict, lat: float, lon: float) -> tuple[float, float, float]:
    """回傳 (離折線距離 m, 內插里程 km, 該處里程遞增方向的方位角)。"""
    best = (float("inf"), 0.0, 0.0)
    kx = 111320 * math.cos(math.radians(lat))
    ky = 110540
    pts = line["pts"]
    for a, b in zip(pts, pts[1:]):
        if b[0] - a[0] > 5:  # 錨點間隔過大，不內插
            continue
        ax, ay = (a[2] - lon) * kx, (a[1] - lat) * ky
        bx, by = (b[2] - lon) * kx, (b[1] - lat) * ky
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg2))
        d = math.hypot(ax + t * dx, ay + t * dy)
        if d < best[0]:
            best = (d, a[0] + t * (b[0] - a[0]), math.degrees(math.atan2(dx, dy)) % 360)
    return best


def locate(lines: list[dict], lat: float, lon: float, road: str | None = None) -> list[dict]:
    """每條國道回傳最接近的一個匹配，依距離排序。"""
    by_road: dict[str, dict] = {}
    for line in lines:
        if road and line["road"] != road:
            continue
        d, km, brg = project(line, lat, lon)
        cur = by_road.get(line["road"])
        if cur is None or d < cur["offset_m"]:
            near_levels = set(cur["_levels"]) if cur else set()
            by_road[line["road"]] = {"road": line["road"], "km": km, "offset_m": d, "_bearing": brg, "_levels": near_levels}
        if d < 100:
            by_road[line["road"]]["_levels"].add(line["elevated"])
    return sorted(by_road.values(), key=lambda r: r["offset_m"])


def parse_latlon(s: str) -> tuple[float, float]:
    try:
        lat, lon = (float(x) for x in s.replace(" ", "").split(","))
    except ValueError:
        raise UserError(f"座標格式應為「緯度,經度」，收到：{s}") from None
    if not (21 < lat < 26.5 and 119 < lon < 123):
        raise UserError(f"座標不在台灣範圍內（順序應為緯度,經度）：{s}")
    return lat, lon


# ---------- 訊息判讀 ----------

RE_ROAD = re.compile(r"(國|台|快)\s*(\d+)\s*(甲|乙)?")
RE_RANGE = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:-|~|至)\s*(\d+(?:\.\d+)?)\s*(?:[Kk](?![Mm])|(?=\s*(?:多處)?壅塞))"
)
RE_POINT = re.compile(r"(?<![\d.\-~至])(\d+(?:\.\d+)?)\s*[Kk](?![Mm])")


def classify(text: str, type_: str | None) -> str:
    if type_ == "1" or re.search(r"至.+約\s*\d+\s*分", text):
        return "travel_time"
    if re.search(r"事故|散落物|掉落物|故障車|火燒車|車禍", text) and not re.search(r"死|傷|年|月", text):
        return "incident"
    if re.search(r"壅塞|回堵|車多", text) and "注意壅塞" not in text:
        return "congestion"
    if re.search(r"施工|搶修|整修|封|管制|演練", text) and "行經施工路段" not in text:
        return "work"
    if re.search(r"天候|天侯|天雨|雨中|雨天|濕滑|溼滑|濃霧|強風|側風", text):
        return "weather"
    return "advisory"


def match_places(text: str, table: dict[str, float]) -> tuple[str, float, float, str | None] | None:
    """文字中的「甲至乙」或「某某出口／入口」對應到交流道里程。同名的交流道與系統交流道，文字沒寫「系統」時取前者。
    第四個值是緊貼地名的方向字（「北台北出口」「中興北入」的「北」），沒有則為 None。"""
    cores: dict[str, str] = {}
    for name in sorted(table, key=lambda n: (n.endswith("系統"), n)):
        core = re.sub(r"(交流道|系統|端)$", "", name)
        if len(core) >= 2 and (core not in cores or name in text):
            cores[core] = name
    alt = "|".join(re.escape(c) for c in sorted(cores, key=len, reverse=True))
    if not alt:
        return None
    # 地名前的方向字須緊接在非中文字或「封閉往向」之後，避免把別的詞的一部分當成方向
    before = r"(?:(?<![\u4e00-\u9fff])|(?<=[封閉往向]))([南北東西])?"
    m = re.search(rf"{before}({alt})(?:交流道|系統)?至({alt})", text)
    if m:
        a, b = cores[m.group(2)], cores[m.group(3)]
        return f"{a}至{b}", table[a], table[b], ZH_DIR.get(m.group(1))
    m = re.search(rf"{before}({alt})(?:交流道|系統)?([南北東西])?向?(?:出入口|出口|入口|出|入)", text)
    if not m:  # 方向字前是其他中文字時，不取前綴方向再比一次
        m = re.search(rf"()({alt})(?:交流道|系統)?([南北東西])?向?(?:出入口|出口|入口|出|入)", text)
    if m:
        name = cores[m.group(2)]
        return name, table[name], table[name], ZH_DIR.get(m.group(3) or m.group(1))
    return None


def interpret(text: str, board: dict, places: dict[str, dict[str, float]]) -> dict:
    """從看板文字判讀事件所在國道、方向與里程範圍；判讀不出的欄位為 None。"""
    m = RE_ROAD.search(text)
    if m:
        road_label = m.group(1) + m.group(2) + (m.group(3) or "")
        road = m.group(2) if m.group(1) == "國" and not m.group(3) and m.group(2) in INC_DIR else None
    else:
        road_label, road = "國" + board["road"], board["road"]
    same_road = road == board["road"]
    level = "高架" if "高架" in text and road == "1" else "平面" if "平面" in text and road == "1" else None
    if level is None and same_road and not m and board["elevated"]:
        level = "高架"

    both_dirs = "雙向" in text
    dm = None if both_dirs else re.search(r"([南北東西])[向上下]", text)
    direction = ZH_DIR[dm.group(1)] if dm else None
    if road and direction and direction not in (INC_DIR[road], DEC_DIR[road]):
        road_label = "其他道路"
        road = None  # 方向與這條國道不符（例如國 1 看板上的「西向」），講的是沒寫出名稱的別條路
    km_from = km_to = None
    place = None
    rest = text[m.end():] if m else text
    r = RE_RANGE.search(rest)
    if r:
        km_from, km_to = float(r.group(1)), float(r.group(2))
        if direction is None and road and km_from != km_to and not both_dirs:
            direction = INC_DIR[road] if km_to > km_from else DEC_DIR[road]
    else:
        p = RE_POINT.search(rest)
        if p:
            km_from = km_to = float(p.group(1))
        elif road:
            hit = match_places(text, places.get(road, {}))
            if hit:
                place, km_from, km_to, hint = hit
                if direction is None and hint in (INC_DIR[road], DEC_DIR[road]):
                    direction = hint
    if direction is None and road and km_from is not None and km_from != km_to and not both_dirs:
        direction = INC_DIR[road] if km_to > km_from else DEC_DIR[road]
    if direction is None and road and same_road and km_from is not None and not both_dirs:
        direction = board["dir"]
    return {
        "road": road,
        "road_label": road_label,
        "level": level,
        "dir": direction,
        "km_from": km_from,
        "km_to": km_to,
        "place": place,
    }


def load_live(boards: dict[str, dict], places, refresh: bool) -> tuple[list[dict], dict]:
    data, from_stale_cache = fetch("CMSLive", LIVE_TTL, refresh)
    root = ET.fromstring(data)
    update = root.findtext(NS + "UpdateTime") or ""
    try:
        age = int((datetime.now(timezone.utc) - datetime.fromisoformat(update)).total_seconds())
    except ValueError:
        age = None
    meta = {
        "data_time": update,
        "age_sec": age,
        "stale": from_stale_cache or age is None or age > STALE_AFTER,
        "source": BASE_URL + "CMSLive.xml",
    }
    msgs = []
    for e in root.iter(NS + "CMSLive"):
        board = boards.get(e.findtext(NS + "CMSID") or "")
        if not board or e.findtext(NS + "Status") not in (None, "0") or e.findtext(NS + "MessageStatus") == "0":
            continue
        for me in e.iter(NS + "Message"):
            text = norm_text(me.findtext(NS + "Text"))
            if not text:
                continue
            cat = classify(text, me.findtext(NS + "Type"))
            msg = {"board": board, "text": text, "category": cat}
            if cat in ("incident", "congestion", "work"):
                msg["where"] = interpret(text, board, places)
            msgs.append(msg)
    return msgs, meta


# ---------- 篩選 ----------

def build_events(msgs: list[dict]) -> list[dict]:
    """把多面看板上的同一則事件合併成一筆（僅限判讀得出國道與里程者）。"""
    events: dict[tuple, dict] = {}
    for m in msgs:
        w = m.get("where")
        if not w or not w["road"] or w["km_from"] is None:
            continue
        key = (m["category"], w["road"], w["level"], w["dir"], w["km_from"], w["km_to"])
        ev = events.get(key)
        if ev is None:
            ev = events[key] = {
                "category": m["category"],
                "road": w["road"],
                "level": w["level"],
                "dir": w["dir"],
                "km_from": w["km_from"],
                "km_to": w["km_to"],
                "place": w["place"],
                "text": m["text"],
                "boards": 0,
            }
        ev["boards"] += 1
        if len(m["text"]) > len(ev["text"]):
            ev["text"] = m["text"]

    # 各看板對同一段壅塞／施工寫的起點常不同（15-24K、18-24K…）：里程範圍重疊的併成一筆
    merged: list[dict] = []
    groups: dict[tuple, list[dict]] = {}
    for ev in events.values():
        if ev["km_from"] == ev["km_to"]:
            merged.append(ev)
        else:
            groups.setdefault((ev["category"], ev["road"], ev["level"], ev["dir"]), []).append(ev)
    for evs in groups.values():
        evs.sort(key=lambda e: min(e["km_from"], e["km_to"]))
        cur = None
        for ev in evs:
            lo, hi = sorted((ev["km_from"], ev["km_to"]))
            if cur and lo <= cur["_hi"]:
                if hi - lo > cur["_span"]:
                    cur["text"], cur["_span"] = ev["text"], hi - lo
                cur["_hi"] = max(cur["_hi"], hi)
                cur["boards"] += ev["boards"]
                cur["merged"] = cur.get("merged", 1) + 1
            else:
                cur = dict(ev, _lo=lo, _hi=hi, _span=hi - lo)
                merged.append(cur)
    for ev in merged:
        if "_lo" in ev:
            descending = ev["km_from"] > ev["km_to"]
            lo, hi = ev.pop("_lo"), ev.pop("_hi")
            ev.pop("_span")
            ev["km_from"], ev["km_to"] = (hi, lo) if descending else (lo, hi)
    return merged


def near_places(table: dict[str, float], km_from: float, km_to: float) -> str | None:
    """里程對應的最近交流道名稱：「內湖–圓山」，起迄同一處時只給一個。"""
    names = {n: k for n, k in table.items() if not re.search(r"轉接道|高架", n)}
    if not names:
        return None
    a, b = (min(names, key=lambda n: abs(names[n] - k)) for k in (km_from, km_to))
    return a if a == b else f"{a}–{b}"


def fmt_event(ev: dict, places: dict[str, dict[str, float]], **extra) -> dict:
    out = {
        "category": CATEGORY_ZH[ev["category"]],
        "road": "國道" + ev["road"] + "號" + (ev["level"] or ""),
        "direction": DIR_ZH.get(ev["dir"], "方向未標示"),
        "km_from": ev["km_from"],
        "km_to": ev["km_to"],
        "text": ev["text"],
        "boards": ev["boards"],
    }
    if ev["place"]:
        out["place"] = ev["place"]
    else:
        near = near_places(places.get(ev["road"], {}), ev["km_from"], ev["km_to"])
        if near:
            out["near"] = near
    if ev.get("merged"):
        out["merged"] = ev["merged"]
    out.update(extra)
    return out


def fmt_board_msg(m: dict, **extra) -> dict:
    b = m["board"]
    out = {
        "category": CATEGORY_ZH[m["category"]],
        "text": m["text"],
        "board_km": round(b["km"], 3),
        "board_direction": DIR_ZH.get(b["dir"], "不分向"),
        "board_at": ("高架 " if b["elevated"] else "") + (b["section"] or "") + ("" if b["mainline"] else "（入口／匝道／地方道路看板）"),
    }
    w = m.get("where")
    if w and w["road_label"] != "國" + b["road"]:
        out["about_other_road"] = w["road_label"]
    out.update(extra)
    return out


def wanted(cat: str, args) -> bool:
    if args.all:
        return True
    return cat in ("incident", "congestion", "work", "weather") or (cat == "travel_time" and args.travel_time)


def cmd_ahead(args, ctx) -> dict:
    boards, places, lines = ctx["boards"], ctx["places"], ctx["lines"]
    pos: dict = {}
    if args.road:
        if args.dir is None or (args.km is None and not args.place):
            raise UserError("以 --road 指定位置時，需同時給 --dir 與 --km（或 --place）")
        road, direction = args.road, args.dir
        km = args.km if args.km is not None else resolve_place(places, road, args.place)
        pos["method"] = "使用者指定"
    else:
        if not args.to:
            raise UserError("需提供 --to（目前座標），並搭配 --from（稍早座標）或 --heading（行進方位角）")
        lat, lon = parse_latlon(args.to)
        cands = [c for c in locate(lines, lat, lon) if c["offset_m"] <= args.max_offset_m]
        if not cands:
            nearest = locate(lines, lat, lon)[:1]
            return {
                "status": "off_freeway",
                "message": "目前座標不在國道 1/2/3/5 號主線附近，無法判定所在路段。",
                "nearest": [{"road": "國道" + c["road"] + "號", "km": round(c["km"], 1), "offset_m": round(c["offset_m"])} for c in nearest],
            }
        prev = None
        if args.from_:
            plat, plon = parse_latlon(args.from_)
            scored = []
            for c in cands:
                p = locate(lines, plat, plon, c["road"])[0]
                if p["offset_m"] <= args.max_offset_m:
                    scored.append((c["offset_m"] + p["offset_m"], c, p))
            if scored:
                _, here, prev = min(scored, key=lambda s: s[0])
            else:
                here = cands[0]
        else:
            here = cands[0]
        road, km = here["road"], here["km"]
        pos.update(method="座標比對", offset_m=round(here["offset_m"]))
        if len(here["_levels"]) > 1:
            pos["note"] = "此處平面與高架重疊，無法由座標分辨；兩者的訊息都會列出。"
        direction = None
        if prev is not None:
            delta = km - prev["km"]
            if abs(delta) >= 0.03:
                direction = INC_DIR[road] if delta > 0 else DEC_DIR[road]
        elif args.heading is not None:
            diff = abs((args.heading - here["_bearing"] + 180) % 360 - 180)
            if diff <= 60:
                direction = INC_DIR[road]
            elif diff >= 120:
                direction = DEC_DIR[road]
        if direction is None:
            return {
                "status": "direction_unknown",
                "message": "無法判定行進方向（兩次定位在國道上的位移不足 30 公尺，或缺少方位）。請隔幾秒再取一次定位，或直接詢問使用者行駛方向。",
                "position": {"road": "國道" + road + "號", "km": round(km, 1), **pos},
            }

    sign = 1 if direction == INC_DIR[road] else -1
    lo, hi = sorted((km, km + sign * args.ahead_km))

    def ahead_dist(k_from, k_to):
        """事件相對於車輛的前方距離（km）：車輛在事件範圍內為 0，已通過為負。"""
        near, far = sorted(((k_from - km) * sign, (k_to - km) * sign))
        return far if far < 0 else max(near, 0.0)

    events_in, events_beyond = [], []
    for ev in build_events(ctx["msgs"]):
        if ev["road"] != road or ev["dir"] not in (direction, None):
            continue
        d = ahead_dist(ev["km_from"], ev["km_to"])
        if d < 0:
            continue
        item = fmt_event(ev, places, distance_km=round(d, 1))
        if d <= args.ahead_km:
            events_in.append(item)
        elif d <= args.lookahead_km:
            events_beyond.append(item)
    events_in.sort(key=lambda e: e["distance_km"])
    events_beyond.sort(key=lambda e: e["distance_km"])

    board_msgs = []
    for m in ctx["msgs"]:
        b = m["board"]
        if b["road"] != road or b["dir"] != direction or not b["mainline"] or not wanted(m["category"], args):
            continue
        d = (b["km"] - km) * sign
        if -args.behind_km <= d <= args.ahead_km:
            board_msgs.append(fmt_board_msg(m, distance_km=round(d, 1)))
    board_msgs.sort(key=lambda x: x["distance_km"])

    return {
        "status": "ok",
        "position": {"road": "國道" + road + "號", "direction": DIR_ZH[direction], "km": round(km, 1), **pos},
        "window": {"ahead_km": args.ahead_km, "km_from": round(lo, 1), "km_to": round(hi, 1)},
        "events_ahead": events_in,
        "events_beyond": events_beyond,
        "board_messages": board_msgs,
    }


def resolve_place(places, road: str, name: str) -> float:
    table = places.get(road, {})
    if name in table:
        return table[name]
    core = re.sub(r"(交流道|系統交流道|系統|端)$", "", name)
    hits = [n for n in table if core and core in n]
    exact = [n for n in hits if re.sub(r"(交流道|系統|端)$", "", n) == core]
    hits = exact or hits
    if len(hits) == 1:
        return table[hits[0]]
    if not hits:
        raise UserError(f"國道{road}號找不到「{name}」。可用 `places --road {road}` 列出名稱。")
    raise UserError(f"「{name}」在國道{road}號有多個符合：{'、'.join(hits)}，請指定其一。")


def cmd_section(args, ctx) -> dict:
    places, lines = ctx["places"], ctx["lines"]
    road = args.road
    note = None
    if args.at:
        lat, lon = parse_latlon(args.at)
        cands = [c for c in locate(lines, lat, lon, road) if c["offset_m"] <= args.max_offset_m]
        if not cands:
            return {"status": "off_freeway", "message": "座標不在國道 1/2/3/5 號主線附近。"}
        road, center = cands[0]["road"], cands[0]["km"]
        lo, hi = center - args.radius_km, center + args.radius_km
    else:
        if not road:
            raise UserError("需指定 --road（或以 --at 給座標）")
        if args.place:
            center = resolve_place(places, road, args.place)
            lo, hi = center - args.radius_km, center + args.radius_km
        else:
            a = args.from_km if args.from_km is not None else (resolve_place(places, road, args.from_place) if args.from_place else None)
            b = args.to_km if args.to_km is not None else (resolve_place(places, road, args.to_place) if args.to_place else None)
            if a is None or b is None:
                raise UserError("需指定範圍：--from-km/--to-km、--from-place/--to-place、--place 或 --at")
            if args.dir is None and a != b and (args.from_place or args.to_place):
                args.dir = INC_DIR[road] if b > a else DEC_DIR[road]
                note = f"依起迄順序推定方向為{DIR_ZH[args.dir]}；要看雙向請加 --both-dirs。"
            lo, hi = sorted((a, b))
    if args.both_dirs:
        args.dir, note = None, None

    events = []
    for ev in build_events(ctx["msgs"]):
        if ev["road"] != road or (args.dir and ev["dir"] not in (args.dir, None)):
            continue
        a, b = sorted((ev["km_from"], ev["km_to"]))
        if b >= lo and a <= hi:
            events.append(fmt_event(ev, places))
    events.sort(key=lambda e: (e["direction"], min(e["km_from"], e["km_to"])))

    board_msgs = []
    for m in ctx["msgs"]:
        b = m["board"]
        if b["road"] != road or not (lo <= b["km"] <= hi) or not wanted(m["category"], args):
            continue
        if args.dir and b["dir"] not in (args.dir, None):
            continue
        if not b["mainline"] and not args.include_local:
            continue
        board_msgs.append(fmt_board_msg(m))
    board_msgs.sort(key=lambda x: (x["board_direction"], x["board_km"]))

    out = {
        "status": "ok",
        "query": {
            "road": "國道" + road + "號",
            "direction": DIR_ZH[args.dir] if args.dir else "雙向",
            "km_from": round(lo, 1),
            "km_to": round(hi, 1),
        },
        "events": events,
        "board_messages": board_msgs,
    }
    if note:
        out["query"]["note"] = note
    return out


def cmd_places(args, ctx) -> dict:
    table = ctx["places"].get(args.road, {})
    items = sorted(table.items(), key=lambda kv: kv[1])
    if args.match:
        items = [kv for kv in items if args.match in kv[0]]
    return {
        "status": "ok",
        "road": "國道" + args.road + "號",
        "mileage_increases": DIR_ZH[INC_DIR[args.road]],
        "places": [{"name": n, "km": km} for n, km in items],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="略過快取重新下載")
    sub = ap.add_subparsers(dest="cmd", required=True)
    roads = sorted(INC_DIR)

    def common(p):
        p.add_argument("--all", action="store_true", help="連宣導、旅行時間訊息一併列出")
        p.add_argument("--travel-time", action="store_true", help="列出旅行時間看板")
        p.add_argument("--max-offset-m", type=float, default=150, help="座標離國道主線多遠以內才算在國道上（預設 150）")

    p = sub.add_parser("ahead", help="行車方向前方的路況")
    p.add_argument("--to", help="目前座標「緯度,經度」")
    p.add_argument("--from", dest="from_", help="稍早的座標（用來判定行進方向；兩點宜相距 100 公尺以上）")
    p.add_argument("--heading", type=float, help="行進方位角（0=北、90=東），沒有 --from 時使用")
    p.add_argument("--road", choices=roads, help="不用座標，直接指定國道（需搭配 --dir 與 --km/--place）")
    p.add_argument("--dir", choices=list(DIR_ZH), help="行駛方向 N/S/E/W")
    p.add_argument("--km", type=float, help="目前里程（公里）")
    p.add_argument("--place", help="目前所在的交流道名稱")
    p.add_argument("--ahead-km", type=float, default=1.0, help="前方查詢距離（預設 1）")
    p.add_argument("--lookahead-km", type=float, default=20.0, help="另外列出此距離內、查詢距離外的事件（預設 20）")
    p.add_argument("--behind-km", type=float, default=3.0, help="一併列出剛通過多遠以內的看板訊息（預設 3）")
    common(p)
    p.set_defaults(func=cmd_ahead)

    p = sub.add_parser("section", help="指定路段／交流道／座標附近的路況")
    p.add_argument("--road", choices=roads)
    p.add_argument("--dir", choices=list(DIR_ZH), help="只看單一方向 N/S/E/W")
    p.add_argument("--both-dirs", action="store_true", help="強制列出雙向")
    p.add_argument("--from-km", type=float)
    p.add_argument("--to-km", type=float)
    p.add_argument("--from-place", help="起點交流道名稱")
    p.add_argument("--to-place", help="迄點交流道名稱")
    p.add_argument("--place", help="單一交流道（搭配 --radius-km）")
    p.add_argument("--at", help="座標「緯度,經度」（搭配 --radius-km）")
    p.add_argument("--radius-km", type=float, default=5.0, help="--place／--at 的前後範圍（預設 5）")
    p.add_argument("--include-local", action="store_true", help="包含入口、匝道、地方道路上的看板")
    common(p)
    p.set_defaults(func=cmd_section)

    p = sub.add_parser("places", help="列出某國道的交流道名稱與里程")
    p.add_argument("--road", choices=roads, required=True)
    p.add_argument("--match", help="名稱關鍵字")
    p.set_defaults(func=cmd_places)

    args = ap.parse_args()
    try:
        boards = load_boards(args.refresh)
        places = load_places(args.refresh)
        ctx = {"boards": boards, "places": places}
        if args.cmd != "places":
            ctx["lines"] = load_polylines(boards, args.refresh) if (getattr(args, "to", None) or getattr(args, "at", None)) else []
            ctx["msgs"], meta = load_live(boards, places, args.refresh)
        out = args.func(args, ctx)
        if args.cmd != "places":
            out["data"] = meta
    except UserError as exc:
        out = {"status": "error", "message": str(exc)}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0 if out.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
