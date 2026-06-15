"""Pure logic for the Claude Code usage menu bar. No IO."""
from __future__ import annotations

import enum
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

# ---- Config ----
WARN = 50.0          # utilization % -> amber
CRIT = 80.0          # utilization % -> red
API_TTL = 180        # seconds between live endpoint calls
BACKOFF_SCHEDULE = [180, 360, 720, 900]  # seconds, on repeated 429s (last = cap)
SHOW_COST = True
BURN_WINDOW_DAYS = 7
CLAUDE_USAGE_URL = "https://claude.ai/settings/usage"  # dropdown link; confirm if it changes

_TOKEN_KEYS = ("in", "out", "cache_w", "cache_r")


def total_tokens(u: dict) -> int:
    """Sum a normalized usage dict (keys: in, out, cache_w, cache_r)."""
    return sum(int(u.get(k, 0) or 0) for k in _TOKEN_KEYS)


class Severity(enum.Enum):
    OK = "ok"
    WARN = "warn"
    CRIT = "crit"


_COLORS = {Severity.OK: "green", Severity.WARN: "orange", Severity.CRIT: "red"}


def severity(util: float) -> Severity:
    if util >= CRIT:
        return Severity.CRIT
    if util >= WARN:
        return Severity.WARN
    return Severity.OK


def color_for(sev: Severity) -> str:
    return _COLORS[sev]


_FRAC = re.compile(r"\.(\d+)")


def parse_iso(ts: str) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp robustly across Python 3.9+. Returns aware UTC-able dt or None."""
    if not isinstance(ts, str):
        return None
    s = ts.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    m = _FRAC.search(s)
    if m and len(m.group(1)) > 6:  # datetime supports at most microseconds
        s = s[: m.start() + 7] + s[m.start() + 1 + len(m.group(1)) :]
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def format_countdown(resets_at: str, now: datetime) -> str:
    dt = parse_iso(resets_at)
    if dt is None:
        return "?"
    secs = int((dt - now).total_seconds())
    if secs <= 0:
        return "now"
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"{days}d{hours:02d}h"
    if hours > 0:
        return f"{hours}h{mins:02d}m"
    return f"{mins}m"


def format_compact(n: int) -> str:
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def short_model(model: str) -> str:
    s = model[len("claude-"):] if model.startswith("claude-") else model
    head, _, tail = s.rpartition("-")
    if head and tail.isdigit() and len(tail) == 8:  # strip trailing -YYYYMMDD
        s = head
    return s


def parse_usage_line(obj) -> Optional[tuple]:
    """Return (date 'YYYY-MM-DD' local, model, normalized-usage) for an assistant
    line that carries token usage; otherwise None."""
    if not isinstance(obj, dict) or obj.get("type") != "assistant":
        return None
    msg = obj.get("message")
    if not isinstance(msg, dict):
        return None
    usage = msg.get("usage")
    if not isinstance(usage, dict):
        return None
    dt = parse_iso(obj.get("timestamp"))
    if dt is None:
        return None
    date = dt.astimezone().strftime("%Y-%m-%d")  # bucket by LOCAL calendar day
    model = msg.get("model") or "unknown"
    u = {
        "in": int(usage.get("input_tokens", 0) or 0),
        "out": int(usage.get("output_tokens", 0) or 0),
        "cache_w": int(usage.get("cache_creation_input_tokens", 0) or 0),
        "cache_r": int(usage.get("cache_read_input_tokens", 0) or 0),
    }
    return (date, model, u)


def window_dates(now: datetime, days: int = BURN_WINDOW_DAYS) -> list:
    """Local 'YYYY-MM-DD' strings for today and the previous days-1 (descending)."""
    local = now.astimezone()
    return [(local - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]


def today_str(now: datetime) -> str:
    return now.astimezone().strftime("%Y-%m-%d")
