"""Side-effecting IO for the usage plugin: Keychain, HTTP, file caches, discovery."""
from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from . import core

OAUTH_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
KEYCHAIN_SERVICE = "Claude Code-credentials"
CACHE_DIR = Path.home() / ".cache" / "claude-usage"
API_CACHE = CACHE_DIR / "usage-api.json"
BURN_CACHE = CACHE_DIR / "burn-cache.json"
_FALLBACK_VERSION = "2.0.0"


class AuthError(Exception):
    pass


class RateLimited(Exception):
    pass


class NetworkError(Exception):
    pass


def read_oauth_token() -> Optional[core.Token]:
    try:
        proc = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, text=True, timeout=10,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return core.parse_credentials(proc.stdout)


def claude_code_version() -> str:
    try:
        proc = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=10)
        out = (proc.stdout or "").strip()
        for token in out.split():
            if token and token[0].isdigit():
                return token
    except (subprocess.SubprocessError, OSError):
        pass
    return _FALLBACK_VERSION


def fetch_usage(access_token: str, ua_version: str) -> dict:
    req = urllib.request.Request(OAUTH_USAGE_URL, headers={
        "Authorization": f"Bearer {access_token}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": f"claude-code/{ua_version}",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise AuthError() from e
        if e.code == 429:
            raise RateLimited() from e
        raise NetworkError(f"HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise NetworkError(str(e)) from e


def discover_transcripts(window_start_ts: float, base: Optional[Path] = None) -> list:
    base = base or (Path.home() / ".claude" / "projects")
    if not base.exists():
        return []
    out = []
    for p in base.glob("**/*.jsonl"):
        try:
            if p.stat().st_mtime >= window_start_ts:
                out.append(p)
        except OSError:
            continue
    return out


def _parse_file(path: Path) -> dict:
    daily: dict = {}
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                parsed = core.parse_usage_line(obj)
                if parsed is None:
                    continue
                date, model, u = parsed
                bucket = daily.setdefault(date, {}).setdefault(
                    model, {"in": 0, "out": 0, "cache_w": 0, "cache_r": 0})
                for k in ("in", "out", "cache_w", "cache_r"):
                    bucket[k] += u[k]
    except OSError:
        pass
    return daily


def compute_burn(files, cache: dict):
    """Return (per_file_daily, new_cache). Reuse cached daily when (size, mtime) unchanged."""
    new_cache: dict = {}
    per_file_daily: dict = {}
    for path in files:
        try:
            st = path.stat()
        except OSError:
            continue
        key = str(path)
        entry = cache.get(key)
        if entry and entry.get("size") == st.st_size and entry.get("mtime") == st.st_mtime:
            daily = entry["daily"]
        else:
            daily = _parse_file(path)
        new_cache[key] = {"size": st.st_size, "mtime": st.st_mtime, "daily": daily}
        per_file_daily[key] = daily
    return per_file_daily, new_cache


def _load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save_json(path: Path, obj) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj), encoding="utf-8")
    except OSError:
        pass


def load_api_cache() -> dict:
    return _load_json(API_CACHE, {})


def save_api_cache(obj: dict) -> None:
    _save_json(API_CACHE, obj)


def load_burn_cache() -> dict:
    return _load_json(BURN_CACHE, {})


def save_burn_cache(obj: dict) -> None:
    _save_json(BURN_CACHE, obj)
