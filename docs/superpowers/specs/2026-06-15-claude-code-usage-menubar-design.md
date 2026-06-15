# Claude Code Usage Menu Bar — Design

- **Date:** 2026-06-15
- **Status:** Approved (design); ready for implementation plan
- **Topic:** A macOS menu bar readout of Claude Code usage, so plan limits and token burn are glanceable without opening claude.ai.

## 1. Goal

Show, in the macOS menu bar at a glance:

1. **5-hour plan-limit %** (the rolling session window that throttles you mid-session).
2. **Weekly plan-limit %** (rolling 7-day cap, all models).
3. **Token burn** today / last 7 days, from local logs (with an approximate cost equivalent).

The two plan-limit windows are the "am I about to get rate-limited?" signal and live in the menu bar itself. Token burn is "how much have I consumed?" and lives in the dropdown.

## 2. Non-goals

- Session **context fill** (`ctx:X%`) — explicitly out of scope (already in the user's statusline).
- Multi-account / org Admin API usage.
- Historical charts / trends UI.
- A standalone `.app` bundle (delivered as a SwiftBar plugin — see §4).
- Refreshing the OAuth token ourselves (see §6.1).

## 3. Data sources (verified 2026-06-15)

### 3.1 Plan limits — undocumented OAuth usage endpoint (authoritative, server-side)

Same data the `/usage` command shows. **Undocumented / community-discovered**; may change without notice.

```
GET https://api.anthropic.com/api/oauth/usage
```

Required headers (all four):

```
Authorization: Bearer <oauth_access_token>
anthropic-beta: oauth-2025-04-20
User-Agent: claude-code/<version>
Content-Type: application/json
```

- The `User-Agent: claude-code/<version>` header is **mandatory** — without it, requests fall into an aggressively rate-limited bucket (persistent 429s).
- Safe poll interval: **no faster than ~180s**. Rate limiting is per access token.

Response shape:

```json
{
  "five_hour":        { "utilization": 33.0, "resets_at": "2026-04-11T07:00:00+00:00" },
  "seven_day":        { "utilization": 13.0, "resets_at": "2026-04-17T00:59:59+00:00" },
  "seven_day_opus":   null,
  "seven_day_sonnet": { "utilization": 1.0, "resets_at": "2026-04-16T03:00:00+00:00" },
  "extra_usage":      { "is_enabled": false, "monthly_limit": null, "used_credits": null, "utilization": null }
}
```

- `utilization` = percent used 0–100 (0 when no active window).
- `resets_at` = ISO8601 UTC; countdowns computed live between polls.
- Per-model weekly fields (`seven_day_opus`, `seven_day_sonnet`) are `null` when unused — shown only when present.

**OAuth token source (macOS):**

```
security find-generic-password -s "Claude Code-credentials" -w
```

Returns JSON with `claudeAiOauth.accessToken`, `claudeAiOauth.refreshToken`, `claudeAiOauth.expiresAt` (epoch **ms**). The Keychain item exists on this machine (`svce="Claude Code-credentials"`, `acct="lithial"`). Reading the secret from a new binary triggers a one-time Keychain ACL prompt ("Always Allow").

### 3.2 Token burn — offline from local transcripts

```
~/.claude/projects/<cwd-slug>/<sessionId>.jsonl
```

Each assistant line carries `.message.usage` with `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`, plus a top-level `timestamp`. Confirmed shape via sampling:

```
{"input_tokens":6,"cache_creation_input_tokens":3978,"cache_read_input_tokens":27025,"output_tokens":122, ...}
```

Burn = sum of the four token fields per assistant message, bucketed by **message timestamp** (so a session crossing midnight attributes correctly). `~/.claude/stats-cache.json` exists with pre-aggregated daily/lifetime totals but is **not used** here: it is often stale (`lastComputedDate`) and `costUSD` is 0 on subscription plans.

## 4. Architecture & deployment

Single deployable Python file, **stdlib-only** (no venv, no pip), run by SwiftBar.

### 4.1 Repo layout

```
tokencount/
  src/claude_usage/
    core.py      # pure logic: parse, bucket, countdown, thresholds, formatting, cost
    io.py        # side effects: keychain read, HTTP, file caches, transcript discovery
    app.py       # main(): wire io -> core -> SwiftBar output; top-level error guard
  plugin/
    claude-usage.60s.py   # thin entry; shebang + executable bit
  tests/
    test_core.py
    fixtures/sample.jsonl
  install.sh     # symlink plugin into SwiftBar Plugins dir
  README.md
  docs/superpowers/specs/2026-06-15-claude-code-usage-menubar-design.md
```

### 4.2 Plugin entry (no build step, no hardcoded paths)

```python
#!/usr/bin/env python3
import sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent   # follows the symlink to repo root
sys.path.insert(0, str(ROOT / "src"))
from claude_usage.app import main
main()
```

`Path(__file__).resolve()` follows SwiftBar's symlink back to the real file in the repo, so `src/` is found without hardcoding. `install.sh` symlinks `plugin/claude-usage.60s.py` into the user's SwiftBar Plugins folder and `chmod +x` it. The `.60s.` segment tells SwiftBar to rerun every 60s.

Testability: `core.py` is pure and imported directly by `tests/`. The plugin file is importable via `importlib` (dotted/odd filename) and runs SwiftBar output only under `main()`.

## 5. UI

### 5.1 Menu bar (glanceable)

```
◔ 5h 33% · 7d 13%
```

Colored by the **hotter** of the two windows: green `<50`, amber `50–80`, red `≥80` (SwiftBar `| color=`). Degraded states: `◔ —` (not logged in / no Keychain item), `◔ …` (first run, no cache). A trailing marker (e.g. `◔ 5h 33% · 7d 13% ⚠︎`) indicates stale data.

### 5.2 Dropdown (SwiftBar syntax after `---`)

```
5-hour window     33%   resets in 2h14m
Weekly (all)      13%   resets in 5d03h
Weekly (Sonnet)    1%   resets in 4d22h      ← only when non-null
---
Token burn (local logs)
  Today        4.2M tok   ≈ $X.XX
  Last 7 days  21.8M tok  ≈ $XX.XX
  Top model    opus-4-8 3.1M
---
Updated 12s ago · next poll 2m48s            ← stale warning here if applicable
↻ Refresh | refresh=true
Open claude.ai usage | href=<usage URL>
```

Numbers formatted compactly (`k`/`M` suffixes). Reset countdowns computed live from cached `resets_at`. The `<usage URL>` to be confirmed at implementation.

## 6. Data flow

### 6.1 Plan limits (per run)

1. Load cached API response (`~/.cache/claude-usage/usage-api.json`: `{ data, fetched_at, backoff_until, backoff_step }`).
2. If cache age `> 180s` (and not within a backoff window): read OAuth token from Keychain, GET the endpoint with the four headers, cache the JSON + `fetched_at`, reset backoff.
3. Else: use cached `data`; compute countdowns live from `resets_at`.

**Error handling (always degrade to last-good cache; never blank, never crash):**

- `429` → exponential backoff `180 → 360 → 720 → cap 900s` (persist `backoff_until`/`backoff_step`); show cached + stale marker.
- `401` / expired `expiresAt` / network error → show cached + stale marker + dropdown hint ("token stale — run Claude Code"). **We do not refresh the token ourselves** — Claude Code refreshes it whenever it runs; we re-read the Keychain on the next eligible poll.
- No Keychain item → `◔ —` + dropdown explanation (not logged in).
- No cache yet + fetch fails → `◔ …`.

`User-Agent` version: derived once (e.g. `claude --version`, falling back to a sane constant); cached to avoid spawning a subprocess every run.

### 6.2 Token burn (per run)

1. Discover `~/.claude/projects/**/*.jsonl` with `mtime` within the last 7 days.
2. Per-file cache (`~/.cache/claude-usage/burn-cache.json`): `path → { size, mtime, daily: { "YYYY-MM-DD": { model: { in, out, cache_w, cache_r } } } }`. If `(size, mtime)` is unchanged, reuse the cached `daily`; else parse the file, adding each assistant message's four token fields keyed by model and by its message-timestamp date, then update the cache. This per-model, per-type granularity is the richest the downstream needs — totals, top-model, and cost all derive from it.
3. Aggregate over a window by summing the nested `daily` across files: `today` (local calendar day) and `last 7 days` (rolling) totals = sum of all four fields; per-model totals drive the **Top model** line (the model with the most tokens over the last 7 days).
4. Cost: small static price map keyed by model → USD per MTok for each type (input / output / cache-write / cache-read), applied to the per-model, per-type sums. Clearly labeled `≈`; one config flag (`SHOW_COST`) disables the cost line entirely. Exact rates filled from Anthropic public pricing at implementation; unknown models fall back to a default rate or show tokens only.

Bucketing by message timestamp (not file mtime) keeps midnight-crossing sessions correct; the `(size, mtime)` cache key means only changed transcripts are re-parsed.

## 7. Configuration (constants at top of `core.py`)

- Color thresholds: `WARN=50`, `CRIT=80`.
- Windows shown in bar: `five_hour`, `seven_day`.
- `SHOW_COST` (default `True`), price map.
- `API_TTL=180`, backoff schedule `[180, 360, 720, 900]`.
- Week semantics: **rolling 7 days** (matches API `seven_day`); "today" = local calendar day.
- Cache dir: `~/.cache/claude-usage/`.

## 8. Module / function breakdown

`core.py` (pure):
- `total_tokens(usage) -> int`
- `parse_usage_line(obj) -> TokenUsage | None` (assistant + has usage, else None)
- `format_countdown(resets_at, now) -> str` ("2h14m", "5d03h", "now")
- `severity(util) -> Severity`; `color_for(severity) -> str`
- `format_compact(n) -> str` (k/M)
- `aggregate_burn(per_file_daily, window) -> BurnTotals` (totals + per-model sums over the window)
- `estimate_cost(tokens_by_model_type, prices) -> float`
- `is_stale(fetched_at, now, ttl) -> bool`; `next_poll_in(...) -> int`
- `build_bar(api, state) -> str`; `build_dropdown(api, burn, meta) -> list[str]`

`io.py` (side effects):
- `read_oauth_token() -> Token | None`
- `fetch_usage(token, ua_version) -> dict` (typed errors: `AuthError`, `RateLimited`, `NetworkError`)
- `discover_transcripts(window_start) -> list[Path]`
- `compute_burn(files, cache) -> per_file_daily` where each entry is `{ date: { model: { in, out, cache_w, cache_r } } }` (+ load/save burn cache)
- `load_api_cache() / save_api_cache()`
- `claude_code_version() -> str` (cached)

`app.py`:
- `main()` — orchestrate; outer `try/except` guarantees valid SwiftBar output on any failure.

## 9. Testing

Unit tests over pure `core` (with small JSONL fixtures):

- `parse_usage_line`: assistant-with-usage parsed; user/tool/malformed/missing-usage lines → `None`.
- Bucketing: tokens attributed to the correct date; a session spanning midnight splits across two days.
- `total_tokens`: includes all four fields (input + output + cache-create + cache-read).
- `format_countdown`: future → compact string; past/zero → "now".
- `severity`/`color_for`: boundaries at 50 and 80.
- `build_bar` / `build_dropdown`: correct strings for normal, stale, no-token, first-run states.
- `is_stale` / `next_poll_in`: TTL boundaries; backoff math.
- Per-file cache reuse: unchanged `(size, mtime)` reuses; changed re-parses.
- `estimate_cost`: known model rates; unknown-model fallback.

End-to-end smoke (run during implementation): execute the plugin for real and confirm it prints valid SwiftBar output with live `five_hour`/`seven_day` numbers, a `---` separator, burn lines, and the footer/actions. Verify degraded paths (no token / forced 401 / offline) still emit valid, non-blank output.

## 10. Acceptance criteria

- `python3 plugin/claude-usage.60s.py` prints: a bar line, `---`, both plan windows with live reset countdowns, burn (today + 7d, with `≈` cost when enabled), and a footer with Refresh + claude.ai link.
- With a valid Keychain token + network, bar `five_hour`/`seven_day` match the `/usage` command.
- The endpoint is not called more than once per 180s across runs; 429 triggers the backoff schedule.
- Every failure mode (no token, 401, 429, offline, first run) degrades to cached/placeholder output — never blank, never a stack trace.
- Unit tests pass.

## 11. Risks

- **Undocumented endpoint** may change or be withdrawn; isolate it in `io.fetch_usage` so a break is contained and the burn half keeps working.
- **Keychain ACL prompt** on first run (one-time "Always Allow").
- **`python3` availability** — relies on macOS Command Line Tools python3; stdlib-only keeps it dependency-free.
- **Price-table drift** — cost is explicitly approximate and centralized for easy update.
- **SwiftBar dependency** — required host; documented in README/`install.sh`.
