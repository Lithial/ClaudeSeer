import sys, json, time, tempfile, unittest, urllib.error, urllib.request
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

class _Resp:
    def __init__(self, body):
        self._b = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._b


def _raise_http(code):
    def fake(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, code, "err", {}, None)
    return fake


class TestFetchUsage(unittest.TestCase):
    def _patch_urlopen(self, fn):
        saved = urllib.request.urlopen
        urllib.request.urlopen = fn
        self.addCleanup(lambda: setattr(urllib.request, "urlopen", saved))

    def test_sends_required_headers_and_parses_body(self):
        captured = {}

        def fake(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.headers.items()}
            return _Resp(b'{"five_hour": {"utilization": 1.0}}')

        self._patch_urlopen(fake)
        out = cio.fetch_usage("ACCESS", "9.9")
        self.assertEqual(out, {"five_hour": {"utilization": 1.0}})
        self.assertEqual(captured["url"], cio.OAUTH_USAGE_URL)
        h = captured["headers"]
        self.assertEqual(h["authorization"], "Bearer ACCESS")
        self.assertEqual(h["anthropic-beta"], "oauth-2025-04-20")
        self.assertEqual(h["user-agent"], "claude-code/9.9")  # mandatory; wrong UA -> 429 bucket

    def test_401_maps_to_auth_error(self):
        self._patch_urlopen(_raise_http(401))
        with self.assertRaises(cio.AuthError):
            cio.fetch_usage("x", "9")

    def test_429_maps_to_rate_limited(self):
        self._patch_urlopen(_raise_http(429))
        with self.assertRaises(cio.RateLimited):
            cio.fetch_usage("x", "9")

    def test_other_http_maps_to_network_error(self):
        self._patch_urlopen(_raise_http(500))
        with self.assertRaises(cio.NetworkError):
            cio.fetch_usage("x", "9")

    def test_urlerror_maps_to_network_error(self):
        def fake(req, timeout=None):
            raise urllib.error.URLError("down")
        self._patch_urlopen(fake)
        with self.assertRaises(cio.NetworkError):
            cio.fetch_usage("x", "9")
