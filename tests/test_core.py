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


if __name__ == "__main__":
    unittest.main()
