#!/usr/bin/env python3
"""查詢國道 1／2／3／5 號某路段此刻的路況（CMS 看板訊息，資料來源 TDX）。輸出 JSON。

query   查一段路：里程範圍、交流道範圍，或某點前後
places  里程與交流道互查（離線，不需金鑰）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import tdx
from boards import (CATEGORIES, DEC_DIR, INC_DIR, ROADS, Board, Event, Message, build_events, is_candidate,
                    make_message, near_places, stops_of)
from tdx import QueryError

TAIPEI = timezone(timedelta(hours=8))
STALE_AFTER_SEC = 600
MAX_TEXTS = 5  # 一件事件最多附幾則不同的原文
# 主線看板的代碼就含國道、方向、里程；靜態表沒有的新看板以此補上
_RE_BOARD_ID = re.compile(r"CMS-N([1235])(H?)-([NSEW])-(\d+(?:\.\d+)?)-M(?!\()")


def load_static() -> Dict[str, Any]:
    return json.loads((tdx.SKILL_DIR / "data" / "static.json").read_text(encoding="utf-8"))


# ---------- 輸入 ----------

def find_place(table: Dict[str, float], name: str) -> Tuple[Optional[str], List[str]]:
    """回傳（唯一符合的名稱, 候選名稱）。"""
    name = name.strip().replace("臺", "台")
    if name in table:
        return name, [name]
    core = re.sub(r"(系統)?(交流道|端)$", r"\1", name)
    if core in table:
        return core, [core]
    hits = [n for n in table if core and core in n]
    return (hits[0] if len(hits) == 1 else None), hits


def resolve_road(places, road: Optional[str], names: List[str]) -> str:
    if road:
        return road
    if not names:
        raise QueryError("road_required", "只給里程時必須指定 --road。")
    found = {r: [find_place(places[r], n)[1] for n in names] for r in ROADS}
    roads = [r for r in ROADS if all(found[r])]
    if len(roads) == 1:
        return roads[0]
    if not roads:
        raise QueryError("place_not_found", f"沒有一條國道同時有「{'、'.join(names)}」。",
                         candidates={n: [r for r in ROADS if found[r][i]] for i, n in enumerate(names)})
    raise QueryError("road_required", f"「{'、'.join(names)}」在多條國道都有，請以 --road 指定。",
                     candidates={r: sorted({h for hs in found[r] for h in hs}) for r in roads})


def resolve_place(places, road: str, name: str) -> float:
    hit, candidates = find_place(places[road], name)
    if hit:
        return places[road][hit]
    if candidates:
        raise QueryError("place_ambiguous", f"「{name}」在國道 {road} 號有多個符合，請指定其一。", candidates=candidates)
    others = {r: hits for r in ROADS if r != road for hits in [find_place(places[r], name)[1]] if hits}
    raise QueryError("place_not_found", f"國道 {road} 號沒有「{name}」。", found_on_other_roads=others)


def resolve_query(args, places) -> Tuple[str, List[str], float, float]:
    """參數 → (國道, 方向清單, 起, 迄)；起迄為 lo ≤ hi。"""
    names = [n for n in (args.from_place, args.to_place, args.place) if n]
    point = [v for v in (args.place, args.km) if v is not None]
    ends = [[v for v in (km, pl) if v is not None] for km, pl in
            ((args.from_km, args.from_place), (args.to_km, args.to_place))]
    if not ((len(point) == 1 and not any(ends)) or (not point and all(len(e) == 1 for e in ends))):
        raise QueryError("invalid_argument", "範圍擇一：起（--from-km／--from-place）加迄（--to-km／--to-place），"
                                             "或單點（--km／--place）加 --radius-km。")
    road = resolve_road(places, args.road, names)

    def to_km(v) -> float:
        km = resolve_place(places, road, v) if isinstance(v, str) else v
        lo, hi = min(places[road].values()), max(places[road].values())
        if not lo <= km <= hi:
            raise QueryError("km_out_of_range", f"國道 {road} 號的里程範圍是 {lo:g}–{hi:g}K。", range=[lo, hi])
        return km

    both = [DEC_DIR[road], INC_DIR[road]]
    if args.dir and args.dir not in both:
        raise QueryError("invalid_direction", f"國道 {road} 號的方向只有 {'、'.join(both)}。")
    if point:
        center = to_km(point[0])
        if args.radius_km <= 0:
            raise QueryError("invalid_argument", "--radius-km 須大於 0。")
        a, b = center - args.radius_km, center + args.radius_km
        directions = both
    else:
        a, b = to_km(ends[0][0]), to_km(ends[1][0])
        # 交流道的起迄順序就是行進方向；里程範圍常不分先後，不推定
        directions = [INC_DIR[road] if b > a else DEC_DIR[road]] if len(names) == 2 and a != b else both
    if args.dir:
        directions = [args.dir]
    elif args.both_dirs:
        directions = both
    return road, directions, round(min(a, b), 3), round(max(a, b), 3)


# ---------- 即時資料 ----------

def board_of(cms_id: str, boards: Dict[str, list]) -> Optional[Board]:
    if cms_id in boards:
        road, elevated, direction, km = boards[cms_id]
        return Board(cms_id, road, elevated, direction, km)
    m = _RE_BOARD_ID.match(cms_id)
    if not m:
        return None
    return Board(cms_id, m.group(1), bool(m.group(2)) or cms_id.endswith("-高架"), m.group(3), float(m.group(4)))


def parse_live(live: Dict[str, Any], static: Dict[str, Any]) -> List[Message]:
    msgs = []
    if not isinstance(live, dict) or not isinstance(live.get("CMSLives"), list):
        raise QueryError("upstream_unavailable", "TDX 即時資料的格式不符預期（沒有 CMSLives）。")
    for rec in live["CMSLives"]:
        board = board_of(rec.get("CMSID") or "", static["boards"])
        if board is None or str(rec.get("Status", 0)) != "0" or str(rec.get("MessageStatus")) == "0":
            continue  # 其他道路、看板故障或沒有顯示內容
        for m in rec.get("Messages") or []:
            type_ = None if m.get("Type") is None else str(m["Type"])
            msg = make_message(board, m.get("Text"), type_, static["places"], static["elevated_ranges"])
            if msg:
                msgs.append(msg)
    return msgs


# ---------- 輸出 ----------

def _in_dirs(direction: Optional[str], directions: List[str]) -> bool:
    return direction is None or direction in directions


def event_out(e: Event, table: Dict[str, float]) -> Dict[str, Any]:
    texts = list(dict.fromkeys(m.text for m in e.messages))
    return {
        "category": e.category, "direction": e.direction, "level": e.level,
        "km_from": e.km_from, "km_to": e.km_to, "near": near_places(table, e.km_from, e.km_to),
        "boards": len({m.board.id for m in e.messages}), "texts": texts[:MAX_TEXTS],
    }


def select(msgs: List[Message], table: Dict[str, float], road: str, directions: List[str],
           lo: float, hi: float) -> Tuple[List[dict], List[dict]]:
    rank = {c: i for i, c in enumerate(CATEGORIES)}
    sign = -1 if directions == [DEC_DIR[road]] else 1  # 單向查詢依行進方向由近到遠
    events = [e for e in build_events(msgs) if e.road == road and _in_dirs(e.direction, directions)
              and min(e.km_from, e.km_to) <= hi and max(e.km_from, e.km_to) >= lo]
    events.sort(key=lambda e: (rank[e.category], sign * e.km_from))

    grouped: Dict[tuple, Dict[str, Any]] = {}
    for m in msgs:
        b, w = m.board, m.where
        if w is None or b.road != road or is_candidate(m) or w.other_road or not _in_dirs(b.direction, directions):
            continue
        # 文字講得出本國道里程（如「某入口封閉」）就以該里程判斷，否則看看板位置
        known = w.road == road and w.km_from is not None and w.km_to is not None
        a, z = sorted((w.km_from, w.km_to)) if known else (b.km, b.km)
        if a > hi or z < lo:
            continue
        g = grouped.setdefault((m.category, b.direction, m.text), {
            "category": m.category, "direction": b.direction, "text": m.text, "board_km": [],
            **({"place_km": a} if known else {}),
            **({"about_road": w.road_label} if w.road is None else {})})
        if b.km not in g["board_km"]:
            g["board_km"].append(b.km)
    for g in grouped.values():
        g["board_km"].sort(key=lambda km: sign * km)
    messages = sorted(grouped.values(), key=lambda g: (rank[g["category"]], sign * g["board_km"][0]))
    return [event_out(e, table) for e in events], messages


def cmd_query(args) -> Dict[str, Any]:
    static = load_static()
    places = static["places"]
    road, directions, lo, hi = resolve_query(args, places)
    live, from_old_cache = tdx.fetch_live()
    events, messages = select(parse_live(live, static), places[road], road, directions, lo, hi)
    raw_time = str(live.get("UpdateTime") or "")
    try:
        t = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        t = t.replace(tzinfo=TAIPEI) if t.tzinfo is None else t.astimezone(TAIPEI)
        data_time: Optional[str] = t.isoformat(timespec="seconds")
        stale = from_old_cache or (datetime.now(TAIPEI) - t).total_seconds() > STALE_AFTER_SEC
    except ValueError:
        data_time, stale = None, True
    return {
        "status": "ok",
        "query": {"road": road, "directions": directions, "km": [lo, hi], "near": near_places(places[road], lo, hi)},
        "data": {"time": data_time, "stale": stale, "source": static["source"]},
        "events": events,
        "messages": messages,
    }


def cmd_places(args) -> Dict[str, Any]:
    places = load_static()["places"]
    out: Dict[str, Any] = {"status": "ok"}
    if args.km is not None:
        if not args.road:
            raise QueryError("road_required", "以里程查交流道時必須指定 --road。")
        stops = stops_of(places[args.road])
        before = [s for s in stops if s[1] <= args.km]
        after = [s for s in stops if s[1] > args.km]
        out.update(road=args.road, km=args.km, before=before[-1] if before else None, after=after[0] if after else None)
        return out
    roads = [args.road] if args.road else ROADS
    name = (args.name or "").replace("臺", "台")
    if args.name:
        name = re.sub(r"交流道$", "", name)
    out["places"] = {r: hits for r in roads for hits in [{n: k for n, k in places[r].items() if name in n}] if hits}
    return out


def render(out: Dict[str, Any]) -> str:
    """JSON，清單每筆一行：比全部展開省篇幅。"""
    parts = []
    for k, v in out.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            body = "[\n  " + ",\n  ".join(json.dumps(x, ensure_ascii=False) for x in v) + "\n ]"
        else:
            body = json.dumps(v, ensure_ascii=False)
        parts.append(f' "{k}": {body}')
    return "{\n" + ",\n".join(parts) + "\n}"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    q = sub.add_parser("query", help="查一段路此刻的路況")
    q.add_argument("--road", choices=ROADS, help="國道編號；只用交流道名稱且名稱能唯一對應時可省略")
    q.add_argument("--dir", choices=("N", "S", "E", "W"), help="方向；國 2 為 E／W，其餘 N／S")
    q.add_argument("--both-dirs", action="store_true", help="查雙向（給交流道起迄時預設只查行進方向）")
    q.add_argument("--from-km", type=float)
    q.add_argument("--to-km", type=float)
    q.add_argument("--from-place", metavar="交流道")
    q.add_argument("--to-place", metavar="交流道")
    q.add_argument("--km", type=float, help="單點里程，查前後 --radius-km")
    q.add_argument("--place", metavar="交流道", help="單點交流道，查前後 --radius-km")
    q.add_argument("--radius-km", type=float, default=3.0, help="預設 3")
    p = sub.add_parser("places", help="里程與交流道互查（離線）")
    p.add_argument("--road", choices=ROADS)
    p.add_argument("--km", type=float, help="查這個里程前後的交流道")
    p.add_argument("--name", help="名稱包含的文字")
    args = ap.parse_args(argv)
    try:
        out = {"query": cmd_query, "places": cmd_places}[args.command](args)
    except QueryError as e:
        out = {"status": e.code, "message": e.message, **e.extra}
    print(render(out))
    return 0 if out["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
