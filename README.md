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
