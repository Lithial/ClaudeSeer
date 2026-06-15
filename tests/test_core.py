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
