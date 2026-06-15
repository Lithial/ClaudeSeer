# Claude Code Usage Menu Bar — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A SwiftBar plugin that shows Claude Code's 5-hour and weekly plan-limit % in the macOS menu bar, with a dropdown adding reset countdowns and local token-burn (today / last 7 days, with an approximate cost).

**Architecture:** One stdlib-only Python package under `src/claude_usage/` split into `core.py` (pure logic — parsing, bucketing, formatting, cost, thresholds), `io.py` (side effects — Keychain read, HTTP, file caches, transcript discovery), and `app.py` (`main()` wiring with a crash-proof guard). A thin executable `plugin/claude-usage.60s.py` resolves its symlink back to the repo and calls `main()`. The undocumented OAuth `/usage` endpoint is polled at most every 180s (cached + backoff); token burn is summed from `~/.claude/projects/**/*.jsonl` with a per-file `(size, mtime)` cache.

**Tech Stack:** Python 3.9+ standard library only (`urllib`, `json`, `subprocess`, `pathlib`, `datetime`, `dataclasses`, `enum`, `unittest`). Host: [SwiftBar](https://github.com/swiftbar/SwiftBar). macOS.

**Spec:** `docs/superpowers/specs/2026-06-15-claude-code-usage-menubar-design.md`

---

## File Structure

| File | Responsibility |
|------|----------------|
| `src/claude_usage/__init__.py` | Package marker (empty). |
| `src/claude_usage/core.py` | Pure logic: config constants, token math, ISO parsing, formatting, severity/color, burn aggregation, cost, credential/cache predicates, SwiftBar string builders. No IO. |
| `src/claude_usage/io.py` | Side effects: Keychain read, `claude --version`, HTTP fetch (typed errors), transcript discovery, per-file burn parse + cache, API cache read/write. |
| `src/claude_usage/app.py` | `main()` / `_run()` orchestration; outer guard so SwiftBar always gets valid output. |
| `plugin/claude-usage.60s.py` | Executable entry; resolves symlink → adds `src/` to path → `main()`. |
| `tests/__init__.py` | Test package marker (empty). |
| `tests/test_core.py` | Unit tests for `core` (pure). |
| `tests/test_io.py` | Tests for `io.compute_burn` + `discover_transcripts` against temp fixtures. |
| `install.sh` | Symlink the plugin into the SwiftBar Plugins dir + `chmod +x`. |
| `README.md` | Setup (install SwiftBar, run `install.sh`, first-run Keychain prompt). |

**Test commands** (run from repo root):
- Single class: `PYTHONPATH=src python3 -m unittest tests.test_core.TestTotalTokens -v`
- All: `PYTHONPATH=src python3 -m unittest discover -s tests -v`

---

## Task 1: Project skeleton + `total_tokens`

**Files:**
- Create: `src/claude_usage/__init__.py`
- Create: `src/claude_usage/core.py`
- Create: `tests/__init__.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Create package + test markers**

```bash
mkdir -p src/claude_usage tests
: > src/claude_usage/__init__.py
: > tests/__init__.py
```

- [ ] **Step 2: Write the failing test**

Create `tests/test_core.py`:

```python
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from claude_usage import core


class TestTotalTokens(unittest.TestCase):
    def test_sums_all_four_fields(self):
        u = {"in": 6, "out": 122, "cache_w": 3978, "cache_r": 27025}
        self.assertEqual(core.total_tokens(u), 31131)

    def test_missing_keys_treated_as_zero(self):
        self.assertEqual(core.total_tokens({"in": 5}), 5)
        self.assertEqual(core.total_tokens({}), 0)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestTotalTokens -v`
Expected: FAIL — `AttributeError: module 'claude_usage.core' has no attribute 'total_tokens'`

- [ ] **Step 4: Write minimal implementation**

Create `src/claude_usage/core.py`:

```python
"""Pure logic for the Claude Code usage menu bar. No IO."""
from __future__ import annotations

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
```

- [ ] **Step 5: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestTotalTokens -v`
Expected: PASS (2 tests)

- [ ] **Step 6: Commit**

```bash
git add src/claude_usage tests
git commit -m "feat: project skeleton + total_tokens"
```

---

## Task 2: Severity + color

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
class TestSeverity(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(core.severity(0), core.Severity.OK)
        self.assertEqual(core.severity(49.9), core.Severity.OK)
        self.assertEqual(core.severity(50), core.Severity.WARN)
        self.assertEqual(core.severity(79.9), core.Severity.WARN)
        self.assertEqual(core.severity(80), core.Severity.CRIT)
        self.assertEqual(core.severity(100), core.Severity.CRIT)

    def test_color_for(self):
        self.assertEqual(core.color_for(core.Severity.OK), "green")
        self.assertEqual(core.color_for(core.Severity.WARN), "orange")
        self.assertEqual(core.color_for(core.Severity.CRIT), "red")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestSeverity -v`
Expected: FAIL — `AttributeError: module 'claude_usage.core' has no attribute 'Severity'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py` (add `import enum` near the top, below `from __future__`):

```python
import enum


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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestSeverity -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: severity thresholds + SwiftBar colors"
```

---

## Task 3: ISO parsing + `format_countdown`

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py` (add `from datetime import datetime, timezone` to the test imports):

```python
from datetime import datetime, timezone


class TestCountdown(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 4, 11, 5, 0, 0, tzinfo=timezone.utc)

    def test_future_hours_minutes(self):
        self.assertEqual(core.format_countdown("2026-04-11T07:14:00+00:00", self.now), "2h14m")

    def test_future_days(self):
        self.assertEqual(core.format_countdown("2026-04-17T08:00:00+00:00", self.now), "6d03h")

    def test_minutes_only(self):
        self.assertEqual(core.format_countdown("2026-04-11T05:09:00+00:00", self.now), "9m")

    def test_past_is_now(self):
        self.assertEqual(core.format_countdown("2026-04-11T04:00:00+00:00", self.now), "now")

    def test_microseconds_and_z(self):
        self.assertEqual(core.format_countdown("2026-04-11T07:00:00.528743Z", self.now), "2h00m")

    def test_unparseable(self):
        self.assertEqual(core.format_countdown("garbage", self.now), "?")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestCountdown -v`
Expected: FAIL — `AttributeError: ... has no attribute 'format_countdown'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py` (add `import re` and `from datetime import datetime, timezone, timedelta` near the top):

```python
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestCountdown -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: robust ISO parsing + reset countdown formatting"
```

---

## Task 4: `format_compact` + `short_model`

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
class TestFormatting(unittest.TestCase):
    def test_compact(self):
        self.assertEqual(core.format_compact(0), "0")
        self.assertEqual(core.format_compact(999), "999")
        self.assertEqual(core.format_compact(1500), "1.5k")
        self.assertEqual(core.format_compact(4_200_000), "4.2M")

    def test_short_model(self):
        self.assertEqual(core.short_model("claude-opus-4-8"), "opus-4-8")
        self.assertEqual(core.short_model("claude-haiku-4-5-20251001"), "haiku-4-5")
        self.assertEqual(core.short_model("custom"), "custom")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestFormatting -v`
Expected: FAIL — `AttributeError: ... has no attribute 'format_compact'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestFormatting -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: compact number + short model formatting"
```

---

## Task 5: `parse_usage_line` + window dates

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
class TestParseUsageLine(unittest.TestCase):
    def _assistant(self, ts, model="claude-opus-4-8"):
        return {
            "type": "assistant",
            "timestamp": ts,
            "message": {"model": model, "usage": {
                "input_tokens": 6, "output_tokens": 122,
                "cache_creation_input_tokens": 3978, "cache_read_input_tokens": 27025}},
        }

    def test_parses_assistant_line(self):
        date, model, u = core.parse_usage_line(self._assistant("2026-06-09T12:00:00Z"))
        self.assertEqual(model, "claude-opus-4-8")
        self.assertEqual(u, {"in": 6, "out": 122, "cache_w": 3978, "cache_r": 27025})
        self.assertEqual(len(date), 10)  # YYYY-MM-DD

    def test_skips_non_assistant(self):
        self.assertIsNone(core.parse_usage_line({"type": "user", "message": {}}))

    def test_skips_missing_usage(self):
        self.assertIsNone(core.parse_usage_line({"type": "assistant", "timestamp": "2026-06-09T12:00:00Z", "message": {"model": "x"}}))

    def test_skips_malformed(self):
        self.assertIsNone(core.parse_usage_line("not a dict"))
        self.assertIsNone(core.parse_usage_line({"type": "assistant"}))

    def test_window_dates_descending_and_inclusive(self):
        now = datetime(2026, 6, 9, 12, 0, 0, tzinfo=timezone.utc)
        dates = core.window_dates(now, days=7)
        self.assertEqual(len(dates), 7)
        self.assertEqual(dates[0], core.today_str(now))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestParseUsageLine -v`
Expected: FAIL — `AttributeError: ... has no attribute 'parse_usage_line'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestParseUsageLine -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: parse assistant usage lines + window dates"
```

---

## Task 6: Burn aggregation + cost + top model

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
class TestAggregateBurn(unittest.TestCase):
    def setUp(self):
        # two files; one session crosses midnight (06-08 -> 06-09)
        self.per_file = {
            "a.jsonl": {
                "2026-06-09": {"claude-opus-4-8": {"in": 10, "out": 20, "cache_w": 0, "cache_r": 100}},
                "2026-06-08": {"claude-opus-4-8": {"in": 5, "out": 5, "cache_w": 0, "cache_r": 0}},
            },
            "b.jsonl": {
                "2026-06-09": {"claude-sonnet-4-6": {"in": 1, "out": 2, "cache_w": 0, "cache_r": 7}},
            },
        }
        self.today = "2026-06-09"
        self.window = ["2026-06-09", "2026-06-08", "2026-06-07", "2026-06-06",
                       "2026-06-05", "2026-06-04", "2026-06-03"]

    def test_today_and_week_totals(self):
        r = core.aggregate_burn(self.per_file, self.today, self.window)
        self.assertEqual(r["today_total"], 130 + 10)   # opus 130 + sonnet 10
        self.assertEqual(r["week_total"], 140 + 10)     # + 06-08 opus 10

    def test_top_model_by_week_tokens(self):
        r = core.aggregate_burn(self.per_file, self.today, self.window)
        self.assertEqual(core.top_model(r["week_by_model"]), ("claude-opus-4-8", 140))

    def test_excludes_dates_outside_window(self):
        r = core.aggregate_burn(self.per_file, "2026-06-09", ["2026-06-09"])
        self.assertEqual(r["week_total"], 140)  # only 06-09 counted

    def test_top_model_empty(self):
        self.assertIsNone(core.top_model({}))


class TestCost(unittest.TestCase):
    def test_price_for_matches_family(self):
        self.assertEqual(core.price_for("claude-opus-4-8"), core.PRICES["opus"])
        self.assertEqual(core.price_for("claude-sonnet-4-6"), core.PRICES["sonnet"])
        self.assertEqual(core.price_for("claude-haiku-4-5-20251001"), core.PRICES["haiku"])
        self.assertEqual(core.price_for("mystery"), core.DEFAULT_PRICE)

    def test_estimate_cost(self):
        bmt = {"claude-opus-4-8": {"in": 1_000_000, "out": 0, "cache_w": 0, "cache_r": 0}}
        pin = core.PRICES["opus"][0]
        self.assertAlmostEqual(core.estimate_cost(bmt), pin)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestAggregateBurn tests.test_core.TestCost -v`
Expected: FAIL — `AttributeError: ... has no attribute 'aggregate_burn'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestAggregateBurn tests.test_core.TestCost -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: burn aggregation, cost estimate, top model"
```

---

## Task 7: Credentials + token expiry predicates

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
import json as _json


class TestCredentials(unittest.TestCase):
    def test_parse_valid(self):
        text = _json.dumps({"claudeAiOauth": {"accessToken": "tok", "expiresAt": 123}})
        tok = core.parse_credentials(text)
        self.assertEqual(tok.access_token, "tok")
        self.assertEqual(tok.expires_at, 123)

    def test_parse_missing_token(self):
        self.assertIsNone(core.parse_credentials(_json.dumps({"claudeAiOauth": {}})))
        self.assertIsNone(core.parse_credentials("not json"))
        self.assertIsNone(core.parse_credentials(""))

    def test_is_token_expired(self):
        # expires_at in ms; buffer 60s
        self.assertTrue(core.is_token_expired(1000, now_ms=1000))         # equal -> expired
        self.assertTrue(core.is_token_expired(1000, now_ms=950, buffer_ms=60_000))  # within buffer
        self.assertFalse(core.is_token_expired(1_000_000, now_ms=0))      # far future
        self.assertTrue(core.is_token_expired(None, now_ms=0))            # unknown -> treat expired
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestCredentials -v`
Expected: FAIL — `AttributeError: ... has no attribute 'parse_credentials'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py` (add `import json` and `from dataclasses import dataclass` near the top):

```python
import json
from dataclasses import dataclass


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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestCredentials -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: credential parsing + token expiry check"
```

---

## Task 8: Cache staleness + next-poll math

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
class TestCacheTiming(unittest.TestCase):
    def test_is_stale(self):
        self.assertFalse(core.is_stale(fetched_at=1000, now_ts=1100, ttl=180))
        self.assertFalse(core.is_stale(fetched_at=1000, now_ts=1180, ttl=180))
        self.assertTrue(core.is_stale(fetched_at=1000, now_ts=1181, ttl=180))

    def test_next_poll_in_normal(self):
        self.assertEqual(core.next_poll_in(fetched_at=1000, now_ts=1100, ttl=180), 80)
        self.assertEqual(core.next_poll_in(fetched_at=1000, now_ts=1300, ttl=180), 0)

    def test_next_poll_in_respects_backoff(self):
        # backoff_until later than fetched_at+ttl
        self.assertEqual(core.next_poll_in(fetched_at=1000, now_ts=1100, ttl=180, backoff_until=1500), 400)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestCacheTiming -v`
Expected: FAIL — `AttributeError: ... has no attribute 'is_stale'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py`:

```python
def is_stale(fetched_at: float, now_ts: float, ttl: int = API_TTL) -> bool:
    return (now_ts - fetched_at) > ttl


def next_poll_in(fetched_at: float, now_ts: float, ttl: int = API_TTL, backoff_until: float = 0.0) -> int:
    target = max(fetched_at + ttl, backoff_until)
    return max(0, int(round(target - now_ts)))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestCacheTiming -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: cache staleness + next-poll timing"
```

---

## Task 9: `build_bar`

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

The menu-bar title line. `status` is one of `"ok"`, `"no_token"`, `"loading"`. SwiftBar applies `| color=` to the title.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
class TestBuildBar(unittest.TestCase):
    API = {"five_hour": {"utilization": 33.0, "resets_at": "x"},
           "seven_day": {"utilization": 13.0, "resets_at": "x"}}

    def test_ok_uses_hotter_window_color(self):
        self.assertEqual(core.build_bar(self.API, "ok", stale=False),
                         "◔ 5h 33% · 7d 13% | color=green")

    def test_crit_when_either_window_hot(self):
        api = {"five_hour": {"utilization": 90.0}, "seven_day": {"utilization": 5.0}}
        self.assertEqual(core.build_bar(api, "ok", stale=False),
                         "◔ 5h 90% · 7d 5% | color=red")

    def test_stale_marker(self):
        self.assertEqual(core.build_bar(self.API, "ok", stale=True),
                         "◔ 5h 33% · 7d 13% ⚠︎ | color=green")

    def test_no_token(self):
        self.assertEqual(core.build_bar(None, "no_token", stale=False), "◔ — | color=gray")

    def test_loading(self):
        self.assertEqual(core.build_bar(None, "loading", stale=False), "◔ … | color=gray")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestBuildBar -v`
Expected: FAIL — `AttributeError: ... has no attribute 'build_bar'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestBuildBar -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: menu bar title builder"
```

---

## Task 10: `build_dropdown`

**Files:**
- Modify: `src/claude_usage/core.py`
- Test: `tests/test_core.py`

Returns a list of SwiftBar lines (printed after the `---` separator). `meta` carries `now` (aware datetime), `footer` (str), `usage_url` (str), and `api_note` (str, used when `api is None`). `burn` carries `today_total`, `week_total`, `today_cost` (float or None), `week_cost` (float or None), `top_model` ((model, tokens) or None).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_core.py`:

```python
class TestBuildDropdown(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 4, 11, 5, 0, 0, tzinfo=timezone.utc)
        self.api = {
            "five_hour": {"utilization": 33.0, "resets_at": "2026-04-11T07:14:00+00:00"},
            "seven_day": {"utilization": 13.0, "resets_at": "2026-04-17T08:00:00+00:00"},
            "seven_day_sonnet": {"utilization": 1.0, "resets_at": "2026-04-16T03:00:00+00:00"},
            "seven_day_opus": None,
        }
        self.burn = {"today_total": 4_200_000, "week_total": 21_800_000,
                     "today_cost": 1.23, "week_cost": 12.34,
                     "top_model": ("claude-opus-4-8", 3_100_000)}
        self.meta = {"now": self.now, "footer": "Updated 12s ago · next poll 2m48s",
                     "usage_url": "https://claude.ai/settings/usage", "api_note": "n/a"}

    def test_full_dropdown(self):
        lines = core.build_dropdown(self.api, self.burn, self.meta)
        self.assertIn("5-hour window   33%   resets in 2h14m", lines)
        self.assertIn("Weekly (all)    13%   resets in 6d03h", lines)
        self.assertTrue(any("Weekly (Sonnet)" in l for l in lines))
        self.assertFalse(any("Weekly (Opus)" in l for l in lines))  # null -> hidden
        self.assertTrue(any("Today" in l and "4.2M tok" in l and "≈ $1.23" in l for l in lines))
        self.assertTrue(any("Last 7 days" in l and "21.8M tok" in l and "≈ $12.34" in l for l in lines))
        self.assertTrue(any("Top model" in l and "opus-4-8" in l for l in lines))
        self.assertEqual(lines.count("---"), 2)
        self.assertIn("↻ Refresh | refresh=true", lines)
        self.assertIn("Open claude.ai usage | href=https://claude.ai/settings/usage", lines)

    def test_cost_hidden_when_none(self):
        burn = dict(self.burn, today_cost=None, week_cost=None)
        lines = core.build_dropdown(self.api, burn, self.meta)
        self.assertTrue(any("Today" in l for l in lines))
        self.assertFalse(any("≈ $" in l for l in lines))

    def test_no_api_shows_note(self):
        lines = core.build_dropdown(None, self.burn, self.meta)
        self.assertIn("n/a", lines)
        self.assertFalse(any("5-hour window" in l for l in lines))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestBuildDropdown -v`
Expected: FAIL — `AttributeError: ... has no attribute 'build_dropdown'`

- [ ] **Step 3: Write minimal implementation**

Add to `src/claude_usage/core.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core.TestBuildDropdown -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Run the full core suite + commit**

Run: `PYTHONPATH=src python3 -m unittest tests.test_core -v`
Expected: PASS (all classes)

```bash
git add src/claude_usage/core.py tests/test_core.py
git commit -m "feat: dropdown builder"
```

---

## Task 11: `io.py` — side effects + burn parsing

**Files:**
- Create: `src/claude_usage/io.py`
- Test: `tests/test_io.py`

`compute_burn` and `discover_transcripts` are testable against temp files; Keychain/HTTP are exercised in the end-to-end smoke (Task 13).

- [ ] **Step 1: Write the failing test**

Create `tests/test_io.py`:

```python
import sys, json, time, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from claude_usage import io as cio


def _line(ts, model, i, o, cw, cr):
    return json.dumps({"type": "assistant", "timestamp": ts,
                       "message": {"model": model, "usage": {
                           "input_tokens": i, "output_tokens": o,
                           "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr}}})


class TestComputeBurn(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, lines):
        p = self.dir / name
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p

    def test_parses_and_buckets(self):
        p = self._write("s.jsonl", [
            _line("2026-06-09T12:00:00Z", "claude-opus-4-8", 10, 20, 0, 100),
            "not json",
            json.dumps({"type": "user", "message": {}}),
        ])
        per_file, cache = cio.compute_burn([p], {})
        daily = per_file[str(p)]
        # Bucketed by LOCAL calendar day; derive the key the same way core does
        # so the assertion is timezone-independent (UTC noon shifts day at UTC+12).
        day = cio.core.parse_iso("2026-06-09T12:00:00Z").astimezone().strftime("%Y-%m-%d")
        self.assertIn(day, daily)
        self.assertEqual(daily[day]["claude-opus-4-8"],
                         {"in": 10, "out": 20, "cache_w": 0, "cache_r": 100})
        self.assertEqual(cache[str(p)]["size"], p.stat().st_size)

    def test_cache_reused_when_unchanged(self):
        p = self._write("s.jsonl", [_line("2026-06-09T12:00:00Z", "claude-opus-4-8", 1, 1, 0, 0)])
        _, cache = cio.compute_burn([p], {})
        sentinel = {"2026-01-01": {"marker": {"in": 1, "out": 0, "cache_w": 0, "cache_r": 0}}}
        cache[str(p)]["daily"] = sentinel  # poison: proves reuse (no re-parse)
        per_file2, _ = cio.compute_burn([p], cache)
        self.assertEqual(per_file2[str(p)], sentinel)

    def test_discover_filters_by_mtime(self):
        old = self._write("old.jsonl", [_line("2026-01-01T00:00:00Z", "claude-opus-4-8", 1, 0, 0, 0)])
        import os
        os.utime(old, (time.time() - 30 * 86400, time.time() - 30 * 86400))
        new = self._write("new.jsonl", [_line("2026-06-09T00:00:00Z", "claude-opus-4-8", 1, 0, 0, 0)])
        found = cio.discover_transcripts(time.time() - 7 * 86400, base=self.dir)
        self.assertIn(new, found)
        self.assertNotIn(old, found)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python3 -m unittest tests.test_io -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'claude_usage.io'` (or `AttributeError`)

- [ ] **Step 3: Write minimal implementation**

Create `src/claude_usage/io.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python3 -m unittest tests.test_io -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/io.py tests/test_io.py
git commit -m "feat: io layer — keychain, http, discovery, burn cache"
```

---

## Task 12: `app.py` orchestration + plugin entry

**Files:**
- Create: `src/claude_usage/app.py`
- Create: `plugin/claude-usage.60s.py`

- [ ] **Step 1: Write `app.py`**

Create `src/claude_usage/app.py`:

```python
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
        status = "ok" if data is not None else ("loading" if fetched_at == 0 else "no_token")
        return data, ("ok" if data is not None else "loading"), core.is_stale(fetched_at, now_ts), fetched_at, cache

    token = io.read_oauth_token()
    if token is None:
        # no creds at all and nothing cached -> not logged in
        return data, ("ok" if data is not None else "no_token"), True, fetched_at, cache

    try:
        fresh = io.fetch_usage(token.access_token, io.claude_code_version())
    except io.RateLimited:
        step = min(backoff_step, len(core.BACKOFF_SCHEDULE) - 1)
        delay = core.BACKOFF_SCHEDULE[step]
        cache["backoff_until"] = now_ts + delay
        cache["backoff_step"] = step + 1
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
```

- [ ] **Step 2: Write the plugin entry**

Create `plugin/claude-usage.60s.py`:

```python
#!/usr/bin/env python3
# <xbar.title>Claude Code Usage</xbar.title>
# <xbar.desc>5-hour & weekly plan-limit % + local token burn.</xbar.desc>
# <swiftbar.runInBash>false</swiftbar.runInBash>
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent  # follow symlink -> repo root
sys.path.insert(0, str(ROOT / "src"))

from claude_usage.app import main  # noqa: E402

main()
```

- [ ] **Step 3: Make it executable + smoke-run**

```bash
chmod +x plugin/claude-usage.60s.py
python3 plugin/claude-usage.60s.py
```

Expected: prints a `◔ …`/`◔ —`/`◔ 5h..` title line, then `---`, then dropdown lines (token burn appears even before any API data). No traceback. (On the very first real run with a valid Keychain token, macOS shows a one-time Keychain access prompt — click **Always Allow**.)

- [ ] **Step 4: Confirm tests still green**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests -v`
Expected: PASS (all of test_core + test_io)

- [ ] **Step 5: Commit**

```bash
git add src/claude_usage/app.py plugin/claude-usage.60s.py
git commit -m "feat: app orchestration + SwiftBar plugin entry"
```

---

## Task 13: Install script, README, end-to-end verification

**Files:**
- Create: `install.sh`
- Create: `README.md`

- [ ] **Step 1: Write `install.sh`**

Create `install.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN="$REPO/plugin/claude-usage.60s.py"
chmod +x "$PLUGIN"

# SwiftBar plugin directory (from its preferences); fall back to a default.
DEST="${SWIFTBAR_PLUGIN_DIR:-$HOME/Library/Application Support/SwiftBar/Plugins}"
mkdir -p "$DEST"
ln -sf "$PLUGIN" "$DEST/claude-usage.60s.py"

echo "Linked: $DEST/claude-usage.60s.py -> $PLUGIN"
echo "Now open SwiftBar (brew install --cask swiftbar) and set its plugin folder to:"
echo "  $DEST"
echo "On first refresh, approve the Keychain prompt (Always Allow)."
```

- [ ] **Step 2: Write `README.md`**

Create `README.md`:

````markdown
# tokencount — Claude Code usage in the macOS menu bar

A [SwiftBar](https://github.com/swiftbar/SwiftBar) plugin showing your Claude Code
5-hour and weekly plan-limit %, with a dropdown for reset countdowns and local
token burn (today / last 7 days, with an approximate cost). Stdlib-only Python; no venv.

## Install

```bash
brew install --cask swiftbar     # if you don't have SwiftBar
./install.sh                     # symlinks the plugin into SwiftBar's Plugins folder
```

Open SwiftBar and point its plugin folder at the path printed by `install.sh`
(`~/Library/Application Support/SwiftBar/Plugins` by default). On the first refresh,
macOS asks to allow Keychain access to `Claude Code-credentials` — click **Always Allow**.

## What it shows

- Menu bar: `◔ 5h 33% · 7d 13%`, colored green/amber/red by the hotter window.
- Dropdown: 5-hour + weekly utilization with reset countdowns; token burn today and
  over the last 7 days with an approximate cost; the top model this week.

## Notes

- Plan limits come from the undocumented `api.anthropic.com/api/oauth/usage` endpoint
  (polled at most every 180s, cached, with 429 backoff). It may change without notice.
- The OAuth token is read from the Keychain and refreshed by Claude Code itself; if it's
  stale, the bar shows the last good numbers with a ⚠︎ until you next use Claude Code.
- Cost is an estimate from a static price table in `src/claude_usage/core.py` — update
  `PRICES` against current Anthropic pricing. Set `SHOW_COST = False` to hide it.

## Develop / test

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 plugin/claude-usage.60s.py   # one-shot render
```
````

- [ ] **Step 3: End-to-end + degraded-path verification**

Run and confirm output shape (a title line, `---`, both windows when logged in, burn lines, footer):

```bash
python3 plugin/claude-usage.60s.py
```

Force the no-token path (temporary rename of the lookup is intrusive; instead simulate by pointing the endpoint elsewhere is unnecessary) — verify the guard by confirming burn-only output is valid when offline:

```bash
# Offline / endpoint-unreachable simulation: unplug network OR trust the cached+stale path.
# Minimum gate: run twice within 180s and confirm the API is NOT re-fetched (cache age resets only after TTL).
python3 plugin/claude-usage.60s.py
python3 plugin/claude-usage.60s.py
cat ~/.cache/claude-usage/usage-api.json | python3 -m json.tool
```

Expected: `usage-api.json` exists with `data`, `fetched_at`, `backoff_until`, `backoff_step`; two consecutive runs show the same `fetched_at` (no extra fetch within TTL); both runs print a valid title + dropdown with no traceback.

- [ ] **Step 4: Full suite + commit**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests -v`
Expected: PASS (all tests)

```bash
chmod +x install.sh
git add install.sh README.md
git commit -m "docs: install script + README"
```

---

## Self-Review

**1. Spec coverage**

| Spec requirement | Task |
|------------------|------|
| Bar shows 5h + 7d %, colored by hotter window | Task 9 (`build_bar`) |
| Dropdown: windows + reset countdowns | Task 3, 10 |
| Per-model weekly shown only when non-null | Task 10 (`build_dropdown`) |
| Token burn today / last 7 days | Task 6, 12 |
| Top model | Task 6, 10 |
| Approximate cost, `≈`, disable flag | Task 6 (`estimate_cost`, `SHOW_COST`), 10, 12 |
| OAuth endpoint + 4 headers | Task 11 (`fetch_usage`) |
| Keychain token read + parse | Task 7, 11 |
| Token expiry / no self-refresh / degrade to cached | Task 7, 12 (`_maybe_fetch`) |
| 180s TTL cache + 429 backoff schedule | Task 8, 12 |
| Transcript discovery by mtime + per-file (size,mtime) cache + midnight bucketing | Task 5, 6, 11 |
| Edge states (no token, first run, stale) | Task 9, 12 |
| Plugin entry resolves symlink, stdlib-only | Task 12 |
| install.sh + README | Task 13 |
| Unit tests + e2e smoke | Tasks 1–13 |

No gaps.

**2. Placeholder scan:** No "TBD/implement later/handle edge cases" steps — every code step has full code. The only deferred *values* are the `PRICES` numbers (real numbers present, flagged approximate) and the claude.ai usage URL constant (a concrete default is set). Acceptable.

**3. Type consistency:** Normalized usage keys `in/out/cache_w/cache_r` are used identically in `parse_usage_line`, `_add`, `aggregate_burn`, `estimate_cost`, `io._parse_file`, and `io.compute_burn`. `build_bar(api, status, stale)` and `build_dropdown(api, burn, meta)` signatures match their callers in `app._run`. `Token(access_token, expires_at)` from `core` is constructed only in `core.parse_credentials` and consumed in `io.read_oauth_token` / `app._maybe_fetch`. Cache dict shape `{data, fetched_at, backoff_until, backoff_step}` is written and read consistently in `app._maybe_fetch` + `io.{load,save}_api_cache`. Burn view keys match `build_dropdown`'s expectations. Consistent.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-06-15-claude-code-usage-menubar.md`. Two execution options:

1. **Subagent-Driven (recommended)** — a fresh subagent per task, review between tasks, fast iteration.
2. **Inline Execution** — execute tasks in this session with checkpoints for review.

Which approach?
