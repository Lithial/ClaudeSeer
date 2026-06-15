import sys, unittest
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from claude_usage import core


class TestTotalTokens(unittest.TestCase):
    def test_sums_all_four_fields(self):
        u = {"in": 6, "out": 122, "cache_w": 3978, "cache_r": 27025}
        self.assertEqual(core.total_tokens(u), 31131)

    def test_missing_keys_treated_as_zero(self):
        self.assertEqual(core.total_tokens({"in": 5}), 5)
        self.assertEqual(core.total_tokens({}), 0)


class TestSeverity(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(core.severity(0), core.Severity.OK)
        self.assertEqual(core.severity(49.9), core.Severity.OK)
        self.assertEqual(core.severity(50), core.Severity.WARN)
        self.assertEqual(core.severity(79.9), core.Severity.WARN)
        self.assertEqual(core.severity(80), core.Severity.CRIT)
        self.assertEqual(core.severity(100), core.Severity.CRIT)

    def test_color_for(self):
        ok = core.color_for(core.Severity.OK)
        warn = core.color_for(core.Severity.WARN)
        crit = core.color_for(core.Severity.CRIT)
        # distinct color per severity
        self.assertEqual(len({ok, warn, crit}), 3)
        # each severity provides a light,dark hex pair so it stays legible in both menu-bar appearances
        for spec in (ok, warn, crit):
            light, sep, dark = spec.partition(",")
            self.assertEqual(sep, ",", "expected a light,dark color pair")
            self.assertTrue(light.startswith("#") and dark.startswith("#"))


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


class TestFormatting(unittest.TestCase):
    def test_compact(self):
        self.assertEqual(core.format_compact(0), "0")
        self.assertEqual(core.format_compact(999), "999")
        self.assertEqual(core.format_compact(1500), "1.5k")
        self.assertEqual(core.format_compact(4_200_000), "4.2M")
        self.assertEqual(core.format_compact(1_500_000_000), "1.5B")
        self.assertEqual(core.format_compact(2_980_600_000), "3.0B")

    def test_short_model(self):
        self.assertEqual(core.short_model("claude-opus-4-8"), "opus-4-8")
        self.assertEqual(core.short_model("claude-haiku-4-5-20251001"), "haiku-4-5")
        self.assertEqual(core.short_model("custom"), "custom")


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


class TestBuildBar(unittest.TestCase):
    API = {"five_hour": {"utilization": 33.0, "resets_at": "x"},
           "seven_day": {"utilization": 13.0, "resets_at": "x"}}

    def test_ok_uses_hotter_window_color(self):
        self.assertEqual(core.build_bar(self.API, "ok", stale=False),
                         f"◔ 5h 33% · 7d 13% | color={core.color_for(core.Severity.OK)}")

    def test_crit_when_either_window_hot(self):
        api = {"five_hour": {"utilization": 90.0}, "seven_day": {"utilization": 5.0}}
        self.assertEqual(core.build_bar(api, "ok", stale=False),
                         f"◔ 5h 90% · 7d 5% | color={core.color_for(core.Severity.CRIT)}")

    def test_stale_marker(self):
        self.assertEqual(core.build_bar(self.API, "ok", stale=True),
                         f"◔ 5h 33% · 7d 13% ⚠︎ | color={core.color_for(core.Severity.OK)}")

    def test_no_token(self):
        self.assertEqual(core.build_bar(None, "no_token", stale=False), "◔ — | color=gray")

    def test_loading(self):
        self.assertEqual(core.build_bar(None, "loading", stale=False), "◔ … | color=gray")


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


if __name__ == "__main__":
    unittest.main()
