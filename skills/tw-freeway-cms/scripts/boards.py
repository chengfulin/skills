"""看板訊息判讀：一則則看板文字 → 分類、定位、合併成事件。

移植自 tw-freeway-cms Web App 的後端 domain 層，判讀規則須與其一致；純函式、只用標準函式庫、Python 3.9+。

流程：norm_text → classify → interpret → 看板層別推定 → is_candidate → build_events（合併）
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Dict, List, NamedTuple, Optional, Tuple

ROADS = ("1", "2", "3", "5")
INC_DIR = {"1": "S", "2": "E", "3": "S", "5": "S"}  # 里程遞增的行進方向
DEC_DIR = {"1": "N", "2": "W", "3": "N", "5": "N"}
ZH_DIR = {"北": "N", "南": "S", "東": "E", "西": "W"}
CATEGORIES = ("accident", "obstacle", "congestion", "work", "weather")  # 會輸出的類別，依重要性排序

Places = Dict[str, Dict[str, float]]  # {國道: {交流道: 里程}}
Ranges = List[Tuple[float, float]]


@dataclass(frozen=True)
class Board:
    id: str
    road: str
    elevated: bool
    direction: Optional[str]
    km: float


@dataclass(frozen=True)
class Where:
    road: Optional[str]  # None＝講的是別條路
    road_label: str
    level: Optional[str]  # surface／elevated，只有國 1 汐止–楊梅有兩層
    direction: Optional[str]  # None＝雙向或判不出
    km_from: Optional[float]
    km_to: Optional[float]
    place_only: bool  # 只寫了單一出入口，沒有里程
    place_kind: Optional[str]  # exit／entrance／both
    other_road: bool  # 文字寫的國道不是看板所在國道
    level_known: bool  # 層別來自原文或看板旗標
    road_in_text: bool


@dataclass(frozen=True)
class Message:
    board: Board
    text: str
    category: str
    where: Optional[Where]


@dataclass(frozen=True)
class Event:
    category: str
    road: str
    level: Optional[str]
    direction: Optional[str]
    km_from: float  # 依行進方向排序
    km_to: float
    messages: List[Message]  # 涵蓋範圍大的在前


# ---------- 文字與里程 ----------

def norm_text(s: Optional[str]) -> str:
    s = unicodedata.normalize("NFKC", s or "").replace("(圖)", " ")
    return re.sub(r"\s+", " ", s).strip()


def parse_mile(s: Optional[str]) -> Optional[float]:
    """「110K+400」→ 110.4"""
    m = re.match(r"\s*(\d+)K\+(\d+)", s or "")
    return int(m.group(1)) + int(m.group(2)) / 1000 if m else None


def travel_order(direction: Optional[str], a: float, b: float) -> Tuple[float, float]:
    lo, hi = sorted((a, b))
    return (hi, lo) if direction in ("N", "W") else (lo, hi)


# ---------- 分類 ----------

_RE_TRAVEL = re.compile(
    r"至.+約\s*\d+\s*分|(?:往[一-鿿]+|[一-鿿]+\s*[-~]\s*[一-鿿]+)\s*\d+\s*分(?:鐘)?\s*$")
_RE_ACCIDENT = re.compile(r"事故|火燒車|車禍")
_RE_OBSTACLE = re.compile(r"散落物|掉落物|故障車")
_RE_STATISTICS = re.compile(r"死|傷|年|月")  # 宣導統計，不是現場事故
_RE_CONGESTION = re.compile(r"壅塞|回堵|車多")
_RE_WORK = re.compile(r"施工|搶修|整修|封|管制|演練")
_RE_WEATHER = re.compile(
    r"天候|天侯|天雨|雨中|雨天|濕滑|溼滑|濃霧|強風|側風"
    r"|大雨|豪雨|暴雨|下雨|降雨|陣雨|雷雨|起霧|大霧|霧區|陣風|颱風|路滑")


def classify(text: str, type_: Optional[str]) -> str:
    """TDX 的 Type 只有 1（旅行時間）可信，其餘路況都標 7，須由文字判斷。"""
    if type_ == "1" or _RE_TRAVEL.search(text):
        return "travel_time"
    if not _RE_STATISTICS.search(text):
        if _RE_ACCIDENT.search(text):
            return "accident"
        if _RE_OBSTACLE.search(text):
            return "obstacle"
    if _RE_CONGESTION.search(text) and "注意壅塞" not in text:
        return "congestion"
    if _RE_WORK.search(text) and "行經施工路段" not in text:
        return "work"
    if _RE_WEATHER.search(text):
        return "weather"
    return "advisory"


# ---------- 定位 ----------

_LANE = r"(?:[內中外]\d?\s*線|[內外]?路肩|\d+車道)"
_LEVEL = r"(?:(?:汐五|五楊)?高架|平面)"
_DETOUR = rf"改走{_LEVEL}"  # 改道建議，不是事件所在層別
_RE_ROAD = re.compile(r"(國|台|快)\s*(\d+)\s*(甲|乙)?")
_RE_RANGE = re.compile(  # 「n-nK」，或沒寫 K 但後接壅塞／車道詞
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:-|~|至)\s*(\d+(?:\.\d+)?)(?!\d)"
    rf"\s*(?:[Kk](?![Mm])|(?=\s*(?:(?:多處)?壅塞|{_LANE})))")
_RE_POINT = re.compile(r"(?<![\d.\-~至])(\d+(?:\.\d+)?)\s*[Kk](?![Mm])")
_RE_DIR = re.compile(r"([南北東西])[向上下]")
_RE_PLACE_SUFFIX = re.compile(r"(交流道|系統|端)$")
_BEFORE = r"(?:(?<![一-鿿])|(?<=[封閉往向]))([南北東西])?"  # 方向字不可是別的詞的一部分
_GATE = r"(?P<gate>出入口|出口|入口|出|入)"
_GATE_KIND = {"出入口": "both", "出口": "exit", "入口": "entrance"}


class _PlaceHit(NamedTuple):
    km_from: float
    km_to: float
    direction: Optional[str]
    single: bool
    kind: Optional[str]


def _match_places(text: str, table: Dict[str, float]) -> Optional[_PlaceHit]:
    """文字中的「甲至乙」或「某某出口／入口」→ 交流道里程。同名時文字沒寫「系統」就取一般交流道。"""
    cores: Dict[str, str] = {}
    for name in sorted(table, key=lambda n: (n.endswith("系統"), n)):
        core = _RE_PLACE_SUFFIX.sub("", name)
        if len(core) >= 2 and (core not in cores or name in text):
            cores[core] = name
    if not cores:
        return None
    alt = "|".join(re.escape(c) for c in sorted(cores, key=len, reverse=True))
    m = re.search(rf"{_BEFORE}({alt})(?:交流道|系統)?至({alt})", text)
    if m:
        a, b = cores[m.group(2)], cores[m.group(3)]
        return _PlaceHit(table[a], table[b], ZH_DIR.get(m.group(1) or ""), False, None)
    tail = rf"({alt})(?:交流道|系統)?([南北東西])?向?{_GATE}"
    m = re.search(_BEFORE + tail, text) or re.search("()" + tail, text)
    if m:
        km = table[cores[m.group(2)]]
        return _PlaceHit(km, km, ZH_DIR.get(m.group(3) or m.group(1) or ""), True, _GATE_KIND.get(m.group("gate")))
    return None


def interpret(text: str, board: Board, places: Places) -> Where:
    m = _RE_ROAD.search(text)
    road: Optional[str]
    if m:
        label = m.group(1) + m.group(2) + (m.group(3) or "")
        road = m.group(2) if m.group(1) == "國" and not m.group(3) and m.group(2) in INC_DIR else None
        other = m.group(1) == "國" and label != "國" + board.road
    else:
        label, road, other = "國" + board.road, board.road, False
    same_road = road == board.road

    level = None
    if road == "1":
        lm = re.search(r"高架|平面", re.sub(_DETOUR, " ", text))
        level = {"高架": "elevated", "平面": "surface"}[lm.group()] if lm else None

    both_dirs = "雙向" in text
    dm = None if both_dirs else _RE_DIR.search(text)
    direction = ZH_DIR[dm.group(1)] if dm else None
    if road and direction and direction not in (INC_DIR[road], DEC_DIR[road]):
        label, road = "其他道路", None  # 方向與國道不符，講的是沒寫名稱的別條路

    km_from = km_to = None
    single, kind = False, None
    rest = text[m.end():] if m else text
    r = _RE_RANGE.search(rest)
    p = None if r else _RE_POINT.search(rest)
    if r:
        km_from, km_to = float(r.group(1)), float(r.group(2))
    elif p:
        km_from = km_to = float(p.group(1))
    elif road:
        hit = _match_places(text, places.get(road, {}))
        if hit:
            km_from, km_to, single, kind = hit.km_from, hit.km_to, hit.single, hit.kind
            if direction is None and hit.direction in (INC_DIR[road], DEC_DIR[road]):
                direction = hit.direction
    if direction is None and road and km_from is not None and km_to is not None and not both_dirs:
        if km_from != km_to:  # 起迄順序就是行進方向
            direction = INC_DIR[road] if km_to > km_from else DEC_DIR[road]
        elif same_road:
            direction = board.direction
    return Where(road, label, level, direction, km_from, km_to, single, kind, other, level is not None, m is not None)


def _overlaps(w: Where, ranges: Ranges) -> bool:
    if w.km_from is None or w.km_to is None:
        return False
    lo, hi = sorted((w.km_from, w.km_to))
    return any(lo <= b and hi >= a for a, b in ranges)


def _infer_level(board: Board, w: Where, elevated: Ranges) -> Where:
    """原文沒寫層別時：高架看板且里程落在高架段 → 高架；其餘落在高架段的國 1 事件 → 平面。"""
    if w.level_known:
        return w
    if board.elevated and not w.road_in_text:
        if not (board.road == "1" and elevated and w.km_from is not None and not _overlaps(w, elevated)):
            return replace(w, level="elevated", level_known=True)
    if board.road == "1" and w.road == "1" and _overlaps(w, elevated):
        return replace(w, level="surface")
    return w


def make_message(board: Board, raw_text: Optional[str], type_: Optional[str], places: Places,
                 elevated: Ranges) -> Optional[Message]:
    text = norm_text(raw_text)
    if not text:
        return None
    category = classify(text, type_)
    where = _infer_level(board, interpret(text, board, places), elevated) if category in CATEGORIES else None
    return Message(board, text, category, where)


# ---------- 交流道 ----------

_RE_NOT_STOP = re.compile(r"服務區|休息站|轉接|高公局|高架")


def stops_of(table: Dict[str, float]) -> List[Tuple[str, float]]:
    """可作為位置標示的交流道（排除服務區、轉接道等），依里程遞增。"""
    return sorted(((n, k) for n, k in table.items() if not _RE_NOT_STOP.search(n)), key=lambda x: (x[1], x[0]))


def near_places(table: Dict[str, float], a: float, b: float) -> List[str]:
    """起迄里程各自最近的交流道；相同時只回一個。"""
    stops = stops_of(table)
    if not stops:
        return []
    names = [min(stops, key=lambda s: abs(s[1] - km))[0] for km in (a, b)]
    return names[:1] if names[0] == names[1] else names


# ---------- 事件 ----------

def is_candidate(m: Message) -> bool:
    w = m.where
    if w is None or w.road != m.board.road or w.other_road or w.km_from is None or w.km_to is None:
        return False
    if not w.place_only:
        return True
    # 只寫出入口、沒有里程的，只收「某出口壅塞」「某出口事故」
    if w.place_kind != "exit":
        return False
    if m.category == "congestion":
        return "壅塞" in m.text
    return m.category == "accident" and "事故" in m.text.replace("二次事故", "")


def build_events(msgs: List[Message]) -> List[Event]:
    """同類別、國道、層別、方向，且里程重疊或相接的訊息併成一件。

    Web App 另把同一交流道區間內不相連的幾段併成一件；這裡不併，因為各段封的車道可能不同，併了會混用描述。
    """
    groups: Dict[tuple, List[Tuple[float, float, Message]]] = {}
    for m in msgs:
        if is_candidate(m):
            w = m.where
            lo, hi = sorted((w.km_from, w.km_to))
            groups.setdefault((m.category, w.road, w.level, w.direction), []).append((lo, hi, m))

    events: List[Event] = []
    for (category, road, level, direction), items in groups.items():
        merged: List[list] = []  # [lo, hi, [(範圍長度, 訊息)]]
        for lo, hi, m in sorted(items, key=lambda x: x[:2]):
            if merged and lo <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], hi)
                merged[-1][2].append((hi - lo, m))
            else:
                merged.append([lo, hi, [(hi - lo, m)]])
        for lo, hi, members in merged:
            members.sort(key=lambda x: -x[0])
            events.append(Event(category, road, level, direction, *travel_order(direction, lo, hi),
                                [m for _, m in members]))
    return events
