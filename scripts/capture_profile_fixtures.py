"""Capture golden fixture of tool names at each ToolProfile level.

Modeled on W1.1 mahavishnu's capture script. Use before refactoring to lock
the current behavior; subsequent refactors must produce identical tool sets.

Usage:
    cd /Users/les/Projects/session-buddy
    uv run python scripts/capture_profile_fixtures.py [minimal|standard|full]

Default: capture all three profiles.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def _capture(profile: str) -> list[str]:
    """Import session_buddy.server_optimized in a fresh subprocess and list tools."""
    script = (
        "import asyncio, json, os, sys\n"
        f"os.environ['SESSION_BUDDY_TOOL_PROFILE'] = {profile!r}\n"
        "from session_buddy.server_optimized import build_live_server\n"
        "names = sorted(t.name for t in asyncio.run(build_live_server().list_tools()))\n"
        "print(json.dumps(names))\n"
    )
    env = os.environ.copy()
    project_root = str(ROOT.resolve())
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
        env={**env, "PWD": project_root},
        cwd=project_root,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


def main(profiles: list[str]) -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for profile in profiles:
        out_dir = FIXTURES / profile
        out_dir.mkdir(parents=True, exist_ok=True)
        names = _capture(profile)
        (out_dir / "tool_names.json").write_text(json.dumps(names, indent=2) + "\n")
        print(f"{profile}: {len(names)} tools captured → {out_dir}/tool_names.json")


if __name__ == "__main__":
    requested = sys.argv[1:] or ["minimal", "standard", "full"]
    main(requested)
