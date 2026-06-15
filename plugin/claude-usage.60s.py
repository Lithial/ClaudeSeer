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
