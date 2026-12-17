"""TDX 取數：金鑰、token、資料集下載與即時資料快取。只用標準函式庫。"""

from __future__ import annotations

import gzip
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Tuple

AUTH_URL = "https://tdx.transportdata.tw/auth/realms/TDXConnect/protocol/openid-connect/token"
BASE_URL = "https://tdx.transportdata.tw/api/basic/v2/Road/Traffic/"
DATASETS = {
    "live": "Live/CMS/Freeway",
    "cms": "CMS/Freeway",
    "section": "Section/Freeway",
    "vd": "VD/Freeway",
}
KEYS = ("TDX_CLIENT_ID", "TDX_CLIENT_SECRET")
TIMEOUT_SEC = 20
LIVE_TTL_SEC = 60
FALLBACK_MAX_AGE_SEC = 1800  # 取數失敗時，最多沿用多久以前的快取
SKILL_DIR = Path(__file__).resolve().parents[1]  # resolve：以 symlink 安裝時仍找得到 repo 的 .env


class QueryError(Exception):
    """可預期的失敗；訊息不可含金鑰或 token。"""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


def _dotenv_files():
    """skill 目錄的 .env，以及往上到所屬 git repo 根目錄為止的 .env；不在 git repo 內就只看 skill 目錄。"""
    chain = [SKILL_DIR, *SKILL_DIR.parents]
    root = next((i for i, d in enumerate(chain) if (d / ".git").exists()), 0)
    return [d / ".env" for d in chain[:root + 1]]


def credentials() -> Tuple[str, str]:
    found: Dict[str, str] = {k: os.environ[k] for k in KEYS if os.environ.get(k)}
    for path in _dotenv_files():
        if len(found) == len(KEYS):
            break
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            name = name.replace("export ", "", 1).strip()
            value = value.strip().strip("\"'")
            if sep and name in KEYS and value:
                found.setdefault(name, value)
    missing = [k for k in KEYS if k not in found]
    if missing:
        raise QueryError("missing_credentials", f"缺少 {'、'.join(missing)}：請設環境變數，或寫在 {_dotenv_files()[-1]}。")
    return found[KEYS[0]], found[KEYS[1]]


def _request(req: urllib.request.Request, what: str) -> Any:
    req.add_header("Accept-Encoding", "gzip")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
            body = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
        return json.loads(body)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise QueryError("rate_limited", "TDX 限流（免費會員每分鐘 5 次），請一分鐘後再試。") from None
        if what == "token" and e.code in (400, 401, 403):
            raise QueryError("invalid_credentials", f"TDX 不接受這組金鑰（HTTP {e.code}）。") from None
        raise QueryError("upstream_unavailable", f"TDX {what} 回應 HTTP {e.code}。") from None
    except (urllib.error.URLError, socket.timeout, OSError) as e:
        reason = getattr(e, "reason", e)
        raise QueryError("upstream_unavailable", f"連不上 TDX（{what}：{reason}）。") from None
    except ValueError:
        raise QueryError("upstream_unavailable", f"TDX {what} 回應不是 JSON。") from None


def get_token() -> str:
    cid, secret = credentials()
    data = urllib.parse.urlencode(
        {"grant_type": "client_credentials", "client_id": cid, "client_secret": secret}).encode()
    body = _request(urllib.request.Request(AUTH_URL, data=data), "token")
    if not isinstance(body, dict) or not body.get("access_token"):
        raise QueryError("upstream_unavailable", "TDX token 回應沒有 access_token。")
    return body["access_token"]


def fetch(dataset: str, token: str) -> Any:
    req = urllib.request.Request(BASE_URL + DATASETS[dataset] + "?%24format=JSON")
    req.add_unredirected_header("Authorization", f"Bearer {token}")
    return _request(req, dataset)


def _cache_file() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "tw-freeway-cms" / "live.json"


def fetch_live() -> Tuple[Any, bool]:
    """回傳（即時資料, 是否因取數失敗而沿用舊快取）。"""
    path = _cache_file()
    cached, age = None, float("inf")
    try:
        age = time.time() - path.stat().st_mtime
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if cached is not None and 0 <= age < LIVE_TTL_SEC:
        return cached, False
    try:
        body = fetch("live", get_token())
    except QueryError as e:
        if cached is not None and age < FALLBACK_MAX_AGE_SEC and e.code in ("rate_limited", "upstream_unavailable"):
            return cached, True
        raise
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass  # 快取寫不進去不影響查詢
    return body, False
