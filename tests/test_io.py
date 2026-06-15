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
