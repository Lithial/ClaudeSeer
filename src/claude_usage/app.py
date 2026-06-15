"""Wire io -> core -> SwiftBar output. main() never raises."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from . import core, io


def _maybe_fetch(cache: dict, now_ts: float):
    """Return (api_data, status, stale, fetched_at, new_cache_fields).
    status in {"ok","no_token","loading"}. Honors TTL + backoff; degrades to cached on error."""
    data = cache.get("data")
    fetched_at = cache.get("fetched_at", 0.0)
    backoff_until = cache.get("backoff_until", 0.0)
    backoff_step = cache.get("backoff_step", 0)

    fresh_enough = not core.is_stale(fetched_at, now_ts) and data is not None
    in_backoff = now_ts < backoff_until
    if fresh_enough or in_backoff:
        return data, ("ok" if data is not None else "loading"), core.is_stale(fetched_at, now_ts), fetched_at, cache

    token = io.read_oauth_token()
    if token is None:
        # no creds at all and nothing cached -> not logged in
        return data, ("ok" if data is not None else "no_token"), True, fetched_at, cache
    if core.is_token_expired(token.expires_at, now_ts * 1000):
        # token expired; Claude Code refreshes it while running — degrade until then
        return data, ("ok" if data is not None else "loading"), True, fetched_at, cache

    try:
        fresh = io.fetch_usage(token.access_token, io.claude_code_version())
    except io.RateLimited:
        step = min(backoff_step, len(core.BACKOFF_SCHEDULE) - 1)
        delay = core.BACKOFF_SCHEDULE[step]
        cache["backoff_until"] = now_ts + delay
        cache["backoff_step"] = min(step + 1, len(core.BACKOFF_SCHEDULE) - 1)
        io.save_api_cache(cache)
        return data, ("ok" if data is not None else "loading"), True, fetched_at, cache
    except (io.AuthError, io.NetworkError):
        return data, ("ok" if data is not None else "loading"), True, fetched_at, cache

    cache.update({"data": fresh, "fetched_at": now_ts, "backoff_until": 0.0, "backoff_step": 0})
    io.save_api_cache(cache)
    return fresh, "ok", False, now_ts, cache


def _burn_view(now: datetime):
    window = core.window_dates(now)
    window_start_ts = time.time() - core.BURN_WINDOW_DAYS * 86400
    files = io.discover_transcripts(window_start_ts)
    per_file, new_cache = io.compute_burn(files, io.load_burn_cache())
    io.save_burn_cache(new_cache)
    agg = core.aggregate_burn(per_file, core.today_str(now), window)
    today_cost = core.estimate_cost(agg["today_by_model_type"]) if core.SHOW_COST else None
    week_cost = core.estimate_cost(agg["week_by_model_type"]) if core.SHOW_COST else None
    return {
        "today_total": agg["today_total"],
        "week_total": agg["week_total"],
        "today_cost": today_cost,
        "week_cost": week_cost,
        "top_model": core.top_model(agg["week_by_model"]),
    }


def _footer(fetched_at: float, now_ts: float, status: str) -> str:
    if status == "no_token":
        return "Not logged in — run Claude Code"
    if fetched_at == 0:
        return "Fetching…"
    age = int(now_ts - fetched_at)
    nxt = core.next_poll_in(fetched_at, now_ts)
    note = "  ·  stale (token may need a Claude Code run)" if core.is_stale(fetched_at, now_ts) else ""
    return f"Updated {age}s ago · next poll {nxt}s{note}"


def _run() -> None:
    now = datetime.now(timezone.utc)
    now_ts = time.time()
    cache = io.load_api_cache()
    api, status, stale, fetched_at, _ = _maybe_fetch(cache, now_ts)
    burn = _burn_view(now)
    api_note = ("Not logged in — run Claude Code, then Refresh"
                if status == "no_token" else "Plan limits unavailable (offline?)")
    meta = {"now": now, "footer": _footer(fetched_at, now_ts, status),
            "usage_url": core.CLAUDE_USAGE_URL, "api_note": api_note}

    print(core.build_bar(api, status, stale))
    print("---")
    for line in core.build_dropdown(api, burn, meta):
        print(line)


def main() -> None:
    try:
        _run()
    except Exception as e:  # SwiftBar must always get a valid title
        print("◔ ! | color=gray")
        print("---")
        print(f"usage plugin error: {e}")
