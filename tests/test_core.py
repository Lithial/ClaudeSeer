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
        self.assertEqual(core.color_for(core.Severity.OK), "green")
        self.assertEqual(core.color_for(core.Severity.WARN), "orange")
        self.assertEqual(core.color_for(core.Severity.CRIT), "red")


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

    def test_short_model(self):
        self.assertEqual(core.short_model("claude-opus-4-8"), "opus-4-8")
        self.assertEqual(core.short_model("claude-haiku-4-5-20251001"), "haiku-4-5")
        self.assertEqual(core.short_model("custom"), "custom")


if __name__ == "__main__":
    unittest.main()
