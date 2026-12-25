"""Unit tests for the Phase 5 marketplace installer cache substrate.

Covers the default cache root (``~/.agents/skills``, the canonical Skill
publish root), the CLI's default path, and the atomic save/load round-trip
with its adjacent lock file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from session_buddy.mcp.tools import installer_cache


def test_default_cache_dir_uses_agents_skills_root() -> None:
    # Bound at import time; pin the publish-root suffix, not Path.home() now.
    assert installer_cache.DEFAULT_CACHE_DIR.parts[-2:] == (".agents", "skills")


def test_cli_default_path_resolves_under_agents_root() -> None:
    args = installer_cache._build_arg_parser().parse_args(["read"])
    assert args.path == installer_cache.DEFAULT_CACHE_DIR / (
        installer_cache.DEFAULT_CACHE_FILENAME
    )


def test_cli_help_names_default_path() -> None:
    text = installer_cache._build_arg_parser().format_help()
    assert str(installer_cache.DEFAULT_CACHE_DIR) in text


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    cache_path = tmp_path / installer_cache.DEFAULT_CACHE_FILENAME
    cache = installer_cache.upsert_server_run(
        installer_cache.InstallerCache(
            schema_version=installer_cache.SCHEMA_VERSION,
            last_modified=0.0,
            server_runs=[],
        ),
        server="akosha",
        version="0.15.1",
        skills=[{"name": "demo"}],
        clock=lambda: 100.0,
    )
    installer_cache.save_cache(cache, cache_path, clock=lambda: 100.0)

    assert cache_path.exists()
    assert (tmp_path / installer_cache.DEFAULT_LOCK_FILENAME).exists()
    loaded = installer_cache.load_cache(cache_path)
    assert [run.server for run in loaded.server_runs] == ["akosha"]
    assert loaded.server_runs[0].version == "0.15.1"
    assert json.loads(cache_path.read_text(encoding="utf-8"))["last_modified"] == 100.0
    assert [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_cache_lock_times_out_when_held(tmp_path: Path) -> None:
    cache_path = tmp_path / installer_cache.DEFAULT_CACHE_FILENAME
    with (
        installer_cache.install_cache_lock(cache_path, timeout_seconds=1.0),
        pytest.raises(TimeoutError),
        installer_cache.install_cache_lock(cache_path, timeout_seconds=0.0),
    ):
        pass


def test_load_cache_missing_file_returns_empty_cache(tmp_path: Path) -> None:
    loaded = installer_cache.load_cache(
        tmp_path / installer_cache.DEFAULT_CACHE_FILENAME
    )
    assert loaded.server_runs == []
