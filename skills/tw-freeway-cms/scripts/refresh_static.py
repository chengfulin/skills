#!/usr/bin/env python3
"""重建 data/static.json（交流道里程、看板位置、國 1 高架範圍）。

交流道或看板有異動時才需要執行；會向 TDX 發 4 個請求（含換 token），接近免費會員每分鐘 5 次的上限。
    python3 refresh_static.py                    # 從 TDX 下載
    python3 refresh_static.py --from-file X.json # 離線：{"cms": …, "section": …, "vd": …}
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import tdx
from boards import ROADS, parse_mile

STATIC_FILE = tdx.SKILL_DIR / "data" / "static.json"
ROAD_IDS = {"000010": ("1", False), "00001A": ("1", True), "00001B": ("1", True),
            "000020": ("2", False), "000030": ("3", False), "000050": ("5", False)}
# 國 2／3／5 的 RoadID 與聯絡道共用，名稱須完全相符
ROAD_NAMES = {"000020": "國道2號", "000030": "國道3號", "000050": "國道5號"}
MAX_GAP_KM = 5.0  # 高架偵測點間隔超過此值視為中斷


def road_of(rec: Dict[str, Any]) -> Optional[Tuple[str, bool]]:
    rid = rec.get("RoadID")
    if rid not in ROAD_IDS or (rid in ROAD_NAMES and rec.get("RoadName") != ROAD_NAMES[rid]):
        return None
    return ROAD_IDS[rid]


def build_places(sections: List[dict]) -> Dict[str, Dict[str, float]]:
    places: Dict[str, Dict[str, float]] = {r: {} for r in ROADS}
    for s in sections:
        road = road_of(s)
        if not road or road[1]:
            continue
        names, miles = s.get("RoadSection") or {}, s.get("SectionMile") or {}
        for name, mile in ((names.get("Start"), miles.get("StartKM")), (names.get("End"), miles.get("EndKM"))):
            km = parse_mile(mile)
            if name and name.strip() and km is not None:
                places[road[0]].setdefault(name.strip(), km)
    return {r: dict(sorted(t.items(), key=lambda kv: (kv[1], kv[0]))) for r, t in places.items()}


def build_boards(cms: List[dict]) -> Dict[str, list]:
    """{看板代碼: [國道, 是否高架, 方向, 里程]}"""
    out = {}
    for c in cms:
        road, km = road_of(c), parse_mile(c.get("LocationMile"))
        if road and c.get("CMSID") and km is not None:
            d = c.get("RoadDirection")
            out[c["CMSID"]] = [road[0], road[1] or c["CMSID"].endswith("-高架"), d if d in tuple("NSEW") else None, km]
    return out


def _dist_m(p: tuple, q: tuple) -> float:
    x = math.radians(q[2] - p[2]) * math.cos(math.radians((p[1] + q[1]) / 2))
    return math.hypot(x, math.radians(q[1] - p[1])) * 6371000


def build_elevated_ranges(vds: List[dict], cms: List[dict]) -> List[List[float]]:
    """由高架上的偵測器與看板里程推得國 1 高架範圍（兩方向聯集）。"""
    lines: Dict[str, set] = {}
    for recs, pattern in ((vds, r"VD-N\d+H?-([NSEW])-[\d.]+-M"), (cms, r"CMS-N\d+H?-([NSEW])-[\d.]+-M(?!\()")):
        for rec in recs:
            rid = rec.get("VDID") or rec.get("CMSID") or ""
            road, m, km = road_of(rec), re.match(pattern, rid), parse_mile(rec.get("LocationMile"))
            elevated = road and (road[1] or rid.endswith("-高架"))
            if not elevated or road[0] != "1" or not m or km is None:
                continue
            try:
                lat, lon = float(rec["PositionLat"]), float(rec["PositionLon"])
            except (KeyError, TypeError, ValueError):
                continue
            if 21 < lat < 26.5 and 119 < lon < 123:
                lines.setdefault(m.group(1), set()).add((km, lat, lon))
    spans = []
    for raw in lines.values():
        pts = sorted(raw)
        kms = []
        for i, p in enumerate(pts):  # 剔除座標明顯錯置者：離前後點都遠大於里程差
            near = pts[max(i - 1, 0):i] + pts[i + 1:i + 2]
            if not near or any(_dist_m(p, q) <= abs(p[0] - q[0]) * 1500 + 300 for q in near):
                kms.append(p[0])
        if len(kms) < 2:
            continue
        start = prev = kms[0]
        for km in kms[1:]:
            if km - prev > MAX_GAP_KM:
                spans.append([start, prev])
                start = km
            prev = km
        spans.append([start, prev])
    out: List[List[float]] = []
    for lo, hi in sorted(spans):
        if out and lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return out


def build_static(cms: dict, section: dict, vd: dict) -> Dict[str, Any]:
    static = {
        "source": "交通部運輸資料流通服務平臺（TDX）",
        "updated": str(cms.get("UpdateTime", ""))[:10],
        "elevated_ranges": build_elevated_ranges(vd["VDs"], cms["CMSs"]),
        "places": build_places(section["Sections"]),
        "boards": build_boards(cms["CMSs"]),
    }
    if not all(len(t) >= 2 for t in static["places"].values()) or not static["boards"] or not static["elevated_ranges"]:
        raise tdx.QueryError("upstream_unavailable", "TDX 靜態資料不完整，未更新 static.json。")
    return static


def dump(static: Dict[str, Any]) -> str:
    """每個看板一行，讓更新時的 diff 看得出異動。"""
    boards = ",\n".join(f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v)}"
                        for k, v in sorted(static["boards"].items()))
    head = json.dumps({k: v for k, v in static.items() if k != "boards"}, ensure_ascii=False, indent=1)
    return head[:-2] + ',\n "boards": {\n' + boards + "\n }\n}\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-file", type=Path)
    args = ap.parse_args()
    try:
        if args.from_file:
            raw = json.loads(args.from_file.read_text(encoding="utf-8"))
        else:
            token = tdx.get_token()
            raw = {name: tdx.fetch(name, token) for name in ("cms", "section", "vd")}
        static = build_static(raw["cms"], raw["section"], raw["vd"])
    except tdx.QueryError as e:
        print(e.message, file=sys.stderr)
        return 1
    STATIC_FILE.parent.mkdir(exist_ok=True)
    STATIC_FILE.write_text(dump(static), encoding="utf-8")
    print(f"{STATIC_FILE}：{len(static['boards'])} 面看板、{sum(map(len, static['places'].values()))} 個地點、"
          f"國 1 高架 {static['elevated_ranges']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
