"""Pure logic for the Claude Code usage menu bar. No IO."""
from __future__ import annotations

import enum
import json
import re
from datetime import datetime, timezone, timedelta
from typing import Optional
from dataclasses import dataclass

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


# light,dark color pairs (SwiftBar: first=light menu bar, second=dark) — legible in both appearances
_COLORS = {Severity.OK: "#1a7f37,#3fb950", Severity.WARN: "#9a6700,#d29922", Severity.CRIT: "#cf222e,#ff7b72"}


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
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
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


# USD per 1M tokens: (input, output, cache_write, cache_read).
# Approximate Anthropic list prices (cache_write = 1.25x input, cache_read = 0.1x input).
# Update against current published pricing; cost is shown as an estimate only.
PRICES = {
    "opus":   (15.0, 75.0, 18.75, 1.50),
    "sonnet": (3.0, 15.0, 3.75, 0.30),
    "haiku":  (1.0, 5.0, 1.25, 0.10),
}
DEFAULT_PRICE = PRICES["opus"]


def _add(acc: dict, model: str, u: dict) -> None:
    cur = acc.setdefault(model, {"in": 0, "out": 0, "cache_w": 0, "cache_r": 0})
    for k in _TOKEN_KEYS:
        cur[k] += u[k]


def aggregate_burn(per_file_daily: dict, today: str, window) -> dict:
    """Collapse {path: {date: {model: usage}}} into today/week totals + per-model breakdowns."""
    window = set(window)
    today_total = week_total = 0
    today_bmt: dict = {}
    week_bmt: dict = {}
    week_by_model: dict = {}
    for daily in per_file_daily.values():
        for date, by_model in daily.items():
            is_today, is_week = (date == today), (date in window)
            if not (is_today or is_week):
                continue
            for model, u in by_model.items():
                t = total_tokens(u)
                if is_today:
                    today_total += t
                    _add(today_bmt, model, u)
                if is_week:
                    week_total += t
                    week_by_model[model] = week_by_model.get(model, 0) + t
                    _add(week_bmt, model, u)
    return {
        "today_total": today_total,
        "week_total": week_total,
        "today_by_model_type": today_bmt,
        "week_by_model_type": week_bmt,
        "week_by_model": week_by_model,
    }


def price_for(model: str) -> tuple:
    m = model.lower()
    for key in ("opus", "sonnet", "haiku"):
        if key in m:
            return PRICES[key]
    return DEFAULT_PRICE


def estimate_cost(by_model_type: dict) -> float:
    total = 0.0
    for model, u in by_model_type.items():
        pin, pout, pcw, pcr = price_for(model)
        total += (u["in"] * pin + u["out"] * pout + u["cache_w"] * pcw + u["cache_r"] * pcr) / 1_000_000
    return total


def top_model(week_by_model: dict) -> Optional[tuple]:
    if not week_by_model:
        return None
    return max(week_by_model.items(), key=lambda kv: kv[1])


@dataclass
class Token:
    access_token: str
    expires_at: Optional[int]  # epoch milliseconds


def parse_credentials(text: str) -> Optional[Token]:
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    if not isinstance(oauth, dict):
        return None
    access = oauth.get("accessToken")
    if not access:
        return None
    return Token(access_token=access, expires_at=oauth.get("expiresAt"))


def is_token_expired(expires_at, now_ms: float, buffer_ms: int = 60_000) -> bool:
    if expires_at is None:
        return True
    return now_ms + buffer_ms >= float(expires_at)


def is_stale(fetched_at: float, now_ts: float, ttl: int = API_TTL) -> bool:
    return (now_ts - fetched_at) > ttl


def next_poll_in(fetched_at: float, now_ts: float, ttl: int = API_TTL, backoff_until: float = 0.0) -> int:
    target = max(fetched_at + ttl, backoff_until)
    return max(0, int(round(target - now_ts)))


def build_bar(api: Optional[dict], status: str, stale: bool) -> str:
    if status == "no_token":
        return "◔ — | color=gray"
    if status == "loading" or api is None:
        return "◔ … | color=gray"
    five = api["five_hour"]["utilization"]
    seven = api["seven_day"]["utilization"]
    color = color_for(severity(max(five, seven)))
    mark = " ⚠︎" if stale else ""
    return f"◔ 5h {five:.0f}% · 7d {seven:.0f}%{mark} | color={color}"


def _cost_suffix(cost) -> str:
    return f"   ≈ ${cost:.2f}" if cost is not None else ""


def build_dropdown(api: Optional[dict], burn: dict, meta: dict) -> list:
    now = meta["now"]
    lines: list = []
    if api is not None:
        lines.append(f"5-hour window   {api['five_hour']['utilization']:.0f}%   "
                     f"resets in {format_countdown(api['five_hour']['resets_at'], now)}")
        lines.append(f"Weekly (all)    {api['seven_day']['utilization']:.0f}%   "
                     f"resets in {format_countdown(api['seven_day']['resets_at'], now)}")
        for key, label in (("seven_day_sonnet", "Weekly (Sonnet)"), ("seven_day_opus", "Weekly (Opus)")):
            w = api.get(key)
            if w:
                lines.append(f"{label}  {w['utilization']:.0f}%   "
                             f"resets in {format_countdown(w['resets_at'], now)}")
    else:
        lines.append(meta.get("api_note", "Usage unavailable"))

    lines.append("---")
    lines.append("Token burn (local logs)")
    lines.append(f"  Today        {format_compact(burn['today_total'])} tok{_cost_suffix(burn.get('today_cost'))}")
    lines.append(f"  Last 7 days  {format_compact(burn['week_total'])} tok{_cost_suffix(burn.get('week_cost'))}")
    tm = burn.get("top_model")
    if tm:
        lines.append(f"  Top model    {short_model(tm[0])} {format_compact(tm[1])}")

    lines.append("---")
    lines.append(meta["footer"])
    lines.append("↻ Refresh | refresh=true")
    lines.append(f"Open claude.ai usage | href={meta['usage_url']}")
    return lines
