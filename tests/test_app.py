import sys, unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from claude_usage import app, core, io

NOW = 1_000_000.0
VALID = core.Token(access_token="tok", expires_at=int(NOW * 1000) + 10_000_000)
EXPIRED = core.Token(access_token="tok", expires_at=int(NOW * 1000) - 10_000_000)
SAMPLE = {"five_hour": {"utilization": 33.0, "resets_at": "z"},
          "seven_day": {"utilization": 13.0, "resets_at": "z"}}


class _Patch:
    """Temporarily replace attributes on the io module (app calls io.<name>)."""
    def __init__(self, **kw):
        self.kw = kw
        self.saved = {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.saved[k] = getattr(io, k)
            setattr(io, k, v)
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            setattr(io, k, v)


def _boom(*a, **k):
    raise AssertionError("should not have been called")


def _raise(exc):
    def f(*a, **k):
        raise exc()
    return f


class TestMaybeFetch(unittest.TestCase):
    def test_fresh_cache_skips_fetch(self):
        cache = {"data": SAMPLE, "fetched_at": NOW}  # age 0 -> fresh
        with _Patch(read_oauth_token=_boom):
            data, status, stale, fetched_at, _ = app._maybe_fetch(cache, NOW)
        self.assertIs(data, SAMPLE)
        self.assertEqual(status, "ok")
        self.assertFalse(stale)

    def test_in_backoff_skips_fetch(self):
        cache = {"data": SAMPLE, "fetched_at": NOW - 10_000, "backoff_until": NOW + 100}
        with _Patch(read_oauth_token=_boom):
            data, status, stale, _, _ = app._maybe_fetch(cache, NOW)
        self.assertIs(data, SAMPLE)
        self.assertEqual(status, "ok")
        self.assertTrue(stale)  # cached data is old

    def test_stale_triggers_successful_fetch(self):
        saved = {}
        cache = {"data": None, "fetched_at": 0.0}
        with _Patch(read_oauth_token=lambda: VALID, claude_code_version=lambda: "9",
                    fetch_usage=lambda t, v: SAMPLE, save_api_cache=lambda c: saved.update(c)):
            data, status, stale, fetched_at, cache2 = app._maybe_fetch(cache, NOW)
        self.assertIs(data, SAMPLE)
        self.assertEqual(status, "ok")
        self.assertFalse(stale)
        self.assertEqual(fetched_at, NOW)
        self.assertEqual(cache2["data"], SAMPLE)
        self.assertEqual(cache2["backoff_step"], 0)
        self.assertEqual(saved.get("data"), SAMPLE)  # persisted to disk cache

    def test_passes_token_and_version_to_fetch(self):
        seen = {}
        with _Patch(read_oauth_token=lambda: VALID, claude_code_version=lambda: "7.7",
                    fetch_usage=lambda t, v: seen.update(token=t, ver=v) or SAMPLE,
                    save_api_cache=lambda c: None):
            app._maybe_fetch({"data": None, "fetched_at": 0.0}, NOW)
        self.assertEqual(seen["token"], "tok")
        self.assertEqual(seen["ver"], "7.7")

    def test_rate_limited_sets_backoff_and_degrades(self):
        cache = {"data": SAMPLE, "fetched_at": NOW - 10_000, "backoff_step": 0}
        with _Patch(read_oauth_token=lambda: VALID, claude_code_version=lambda: "9",
                    fetch_usage=_raise(io.RateLimited), save_api_cache=lambda c: None):
            data, status, stale, _, cache2 = app._maybe_fetch(cache, NOW)
        self.assertIs(data, SAMPLE)        # still shows last-good
        self.assertEqual(status, "ok")
        self.assertTrue(stale)
        self.assertEqual(cache2["backoff_until"], NOW + core.BACKOFF_SCHEDULE[0])
        self.assertEqual(cache2["backoff_step"], 1)

    def test_backoff_escalates_and_caps(self):
        cache = {"data": SAMPLE, "fetched_at": NOW - 10_000, "backoff_step": 3}
        with _Patch(read_oauth_token=lambda: VALID, claude_code_version=lambda: "9",
                    fetch_usage=_raise(io.RateLimited), save_api_cache=lambda c: None):
            _, _, _, _, cache2 = app._maybe_fetch(cache, NOW)
        self.assertEqual(cache2["backoff_until"], NOW + core.BACKOFF_SCHEDULE[-1])  # capped delay
        self.assertEqual(cache2["backoff_step"], len(core.BACKOFF_SCHEDULE) - 1)    # capped index

    def test_auth_error_degrades(self):
        cache = {"data": SAMPLE, "fetched_at": NOW - 10_000}
        with _Patch(read_oauth_token=lambda: VALID, claude_code_version=lambda: "9",
                    fetch_usage=_raise(io.AuthError), save_api_cache=lambda c: None):
            data, status, stale, _, _ = app._maybe_fetch(cache, NOW)
        self.assertIs(data, SAMPLE)
        self.assertEqual(status, "ok")
        self.assertTrue(stale)

    def test_network_error_degrades_without_data(self):
        cache = {"data": None, "fetched_at": 0.0}
        with _Patch(read_oauth_token=lambda: VALID, claude_code_version=lambda: "9",
                    fetch_usage=_raise(io.NetworkError)):
            data, status, stale, _, _ = app._maybe_fetch(cache, NOW)
        self.assertIsNone(data)
        self.assertEqual(status, "loading")
        self.assertTrue(stale)

    def test_no_token_without_data(self):
        with _Patch(read_oauth_token=lambda: None):
            data, status, stale, _, _ = app._maybe_fetch({"data": None, "fetched_at": 0.0}, NOW)
        self.assertIsNone(data)
        self.assertEqual(status, "no_token")
        self.assertTrue(stale)

    def test_no_token_with_cached_data(self):
        with _Patch(read_oauth_token=lambda: None):
            data, status, stale, _, _ = app._maybe_fetch({"data": SAMPLE, "fetched_at": NOW - 10_000}, NOW)
        self.assertIs(data, SAMPLE)
        self.assertEqual(status, "ok")
        self.assertTrue(stale)

    def test_expired_token_degrades_without_fetch(self):
        # fetch_usage is _boom: this asserts we never attempt a doomed call on an expired token
        cache = {"data": SAMPLE, "fetched_at": NOW - 10_000}
        with _Patch(read_oauth_token=lambda: EXPIRED, fetch_usage=_boom):
            data, status, stale, _, _ = app._maybe_fetch(cache, NOW)
        self.assertIs(data, SAMPLE)
        self.assertEqual(status, "ok")
        self.assertTrue(stale)


class TestFooter(unittest.TestCase):
    def test_no_token(self):
        self.assertEqual(app._footer(0.0, NOW, "no_token"), "Not logged in — run Claude Code")

    def test_fetching(self):
        self.assertEqual(app._footer(0.0, NOW, "loading"), "Fetching…")

    def test_fresh_has_no_stale_note(self):
        s = app._footer(NOW - 12, NOW, "ok")
        self.assertIn("Updated 12s ago", s)
        self.assertIn("next poll", s)
        self.assertNotIn("stale", s)

    def test_stale_note(self):
        self.assertIn("stale", app._footer(NOW - 10_000, NOW, "ok"))


class TestBurnView(unittest.TestCase):
    def test_assembles_burn_with_cost(self):
        now = datetime(2026, 6, 15, 8, 0, 0, tzinfo=timezone.utc)
        today = core.today_str(now)
        per_file = {"f": {today: {"claude-opus-4-8": {"in": 1000, "out": 2000, "cache_w": 0, "cache_r": 0}}}}
        with _Patch(discover_transcripts=lambda ts: ["f"],
                    compute_burn=lambda files, cache: (per_file, {}),
                    load_burn_cache=lambda: {}, save_burn_cache=lambda c: None):
            burn = app._burn_view(now)
        self.assertEqual(burn["today_total"], 3000)
        self.assertEqual(burn["week_total"], 3000)
        self.assertEqual(burn["top_model"], ("claude-opus-4-8", 3000))
        self.assertIsNotNone(burn["today_cost"])  # SHOW_COST default True


if __name__ == "__main__":
    unittest.main()
