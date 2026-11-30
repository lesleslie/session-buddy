"""Tests for the read-only quality probe tier.

The probe tier is the one that can actually supply metrics at session
end, so its contract is worth pinning down: which directory it scans,
which tools it runs, and -- the regression that motivated the tier --
that a probe reading replaces the ``None`` placeholder the DB tier
leaves behind.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from session_buddy.utils import quality_probes, quality_scoring


def _package(tmp_path: Path, name: str = "thing") -> Path:
    """A project directory with an importable package inside it."""
    package = tmp_path / name
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    return package


class TestPackageResolution:
    """Which directory the probes scan."""

    def test_prefers_the_directory_named_after_the_project(
        self, tmp_path: Path
    ) -> None:
        # A repo that also ships a tests package must resolve to the code.
        (tmp_path / "thing").mkdir()
        (tmp_path / "thing" / "__init__.py").write_text("", encoding="utf-8")
        tests = tmp_path / "tests"
        tests.mkdir()
        (tests / "__init__.py").write_text("", encoding="utf-8")

        resolved = quality_probes._package_dir(tmp_path)

        assert resolved is not None
        assert resolved.name == "thing"

    def test_skips_a_tests_package_when_there_is_no_named_one(
        self, tmp_path: Path
    ) -> None:
        tests = tmp_path / "tests"
        tests.mkdir()
        (tests / "__init__.py").write_text("", encoding="utf-8")
        other = tmp_path / "src_pkg"
        other.mkdir()
        (other / "__init__.py").write_text("", encoding="utf-8")

        resolved = quality_probes._package_dir(tmp_path)

        assert resolved is not None
        assert resolved.name == "src_pkg"

    def test_finds_the_package_under_a_src_layout(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        src.mkdir()
        nested = src / "thing"
        nested.mkdir()
        (nested / "__init__.py").write_text("", encoding="utf-8")

        resolved = quality_probes._package_dir(tmp_path)

        assert resolved is not None
        assert resolved.name == "thing"

    def test_returns_none_for_a_directory_with_nothing_to_measure(
        self, tmp_path: Path
    ) -> None:
        # This is what keeps the probes out of the unit tests: they use
        # an empty temporary directory.
        assert quality_probes._package_dir(tmp_path) is None

    def test_returns_none_for_a_missing_directory(self, tmp_path: Path) -> None:
        assert quality_probes._package_dir(tmp_path / "nope") is None


class TestScanTargets:
    """Which directories get scanned once the package is known."""

    def test_scans_the_package_only(self, tmp_path: Path) -> None:
        package = _package(tmp_path)

        targets = quality_probes._scan_targets(tmp_path, package)

        assert targets == [str(package.resolve())]

    def test_adds_scripts_and_examples_when_present(self, tmp_path: Path) -> None:
        package = _package(tmp_path)
        (tmp_path / "scripts").mkdir()
        (tmp_path / "examples").mkdir()

        targets = quality_probes._scan_targets(tmp_path, package)

        assert targets == [
            str(package.resolve()),
            str((tmp_path / "scripts").resolve()),
            str((tmp_path / "examples").resolve()),
        ]

    def test_targets_are_absolute_so_a_path_cannot_read_as_a_flag(
        self, tmp_path: Path
    ) -> None:
        package = _package(tmp_path)

        targets = quality_probes._scan_targets(tmp_path, package)

        for target in targets:
            assert target.startswith("/")
            assert not target.startswith("-")

    def test_a_directory_named_like_an_option_is_refused(self, tmp_path: Path) -> None:
        # A path is an argument, and an argument that reads like an
        # option is an option: without the refusal, a directory called
        # ``--output-format`` would smuggle a flag into a tool's argv.
        sneaky = tmp_path / "--output-format"
        sneaky.mkdir()
        (sneaky / "__init__.py").write_text("", encoding="utf-8")

        with pytest.raises(ValueError, match="reads like an option"):
            quality_probes._scan_targets(tmp_path, sneaky)


class TestProbeScores:
    """How probe outcomes become scoring keys."""

    def test_only_measured_probes_contribute(self) -> None:
        outcomes = {
            "ruff-check": quality_probes.ProbeOutcome("ruff-check", 97.0, 3),
            "pyscn": quality_probes.ProbeOutcome("pyscn", None, 0, "timed out"),
        }

        scores = quality_probes.probe_scores(outcomes)

        assert scores == {"lint_score": 97.0}
        assert "complexity_score" not in scores

    def test_no_outcomes_means_no_scores(self) -> None:
        assert quality_probes.probe_scores({}) == {}


class TestScoreFromFindings:
    """The severity-tier arithmetic, which mirrors the merge gate's."""

    def test_a_clean_scan_scores_one_hundred(self) -> None:
        assert quality_probes._score_from_findings([]) == 100.0

    def test_finding_severities_map_onto_tier_weights(self) -> None:
        findings = [
            SimpleNamespace(severity=SimpleNamespace(value="critical")),
            SimpleNamespace(severity=SimpleNamespace(value="medium")),
        ]

        # critical -> HIGH (10), medium -> LOW (1)
        assert quality_probes._score_from_findings(findings) == 89.0

    def test_the_score_floors_at_zero(self) -> None:
        findings = [
            SimpleNamespace(severity=SimpleNamespace(value="critical"))
            for _ in range(20)
        ]

        assert quality_probes._score_from_findings(findings) == 0.0


class TestPopulateProbeMetrics:
    """The wiring from probe readings into the metrics dict."""

    async def test_a_probe_reading_replaces_a_none_placeholder(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The DB tier leaves {"lint_score": None, ...} placeholders for
        # the metric types it has no history for. A placeholder is not a
        # reading, so the probe's measurement must win.
        metrics: dict[str, object] = {
            "lint_score": None,
            "security_score": None,
            "complexity_score": None,
        }

        async def fake_probes(
            _project_dir: Path,
        ) -> dict[str, quality_probes.ProbeOutcome]:
            return {
                "ruff-check": quality_probes.ProbeOutcome("ruff-check", 100.0, 0),
                "pyscn": quality_probes.ProbeOutcome("pyscn", 100.0, 0),
                "betterleaks": quality_probes.ProbeOutcome("betterleaks", 100.0, 0),
            }

        monkeypatch.setattr(
            quality_probes, "run_quality_probes", fake_probes, raising=True
        )

        await quality_scoring._populate_probe_metrics(Path("."), metrics)

        assert metrics["lint_score"] == 100.0
        assert metrics["complexity_score"] == 100.0
        assert metrics["security_score"] == 100.0

    async def test_a_failed_probe_leaves_the_metrics_alone(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        metrics: dict[str, object] = {"lint_score": None}

        async def boom(_project_dir: Path) -> dict[str, quality_probes.ProbeOutcome]:
            raise RuntimeError("no crackerjack here")

        monkeypatch.setattr(quality_probes, "run_quality_probes", boom, raising=True)

        await quality_scoring._populate_probe_metrics(Path("."), metrics)

        assert metrics == {"lint_score": None}

    async def test_no_outcomes_leaves_the_metrics_alone(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        metrics: dict[str, object] = {"lint_score": None}

        async def nothing(_project_dir: Path) -> dict[str, quality_probes.ProbeOutcome]:
            return {}

        monkeypatch.setattr(quality_probes, "run_quality_probes", nothing, raising=True)

        await quality_scoring._populate_probe_metrics(Path("."), metrics)

        assert metrics == {"lint_score": None}


class TestEnabledHooks:
    """The probe set follows Cracker's enabled hooks."""

    def test_a_disabled_hook_drops_out_of_the_probe_set(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            quality_probes, "_enabled_crackerjack_hooks", lambda: {"ruff-check"}
        )

        selected = {probe.hook for probe in quality_probes._selected_probes()}

        assert selected == {"ruff-check"}

    def test_no_enabled_hooks_means_no_probes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(quality_probes, "_enabled_crackerjack_hooks", set)

        assert quality_probes._selected_probes() == []

    def test_retired_hooks_are_not_in_the_probe_set(self) -> None:
        # complexipy and gitleaks are disabled in Crackerjack today,
        # which is why the probes use pyscn and betterleaks instead.
        hooks = {probe.hook for probe in quality_probes._PROBES}
        assert "complexipy" not in hooks
        assert "gitleaks" not in hooks

    def test_every_probe_has_a_runner(self) -> None:
        for probe in quality_probes._PROBES:
            assert probe.hook in quality_probes._PROBE_RUNNERS
            assert probe.key in {"lint_score", "complexity_score", "security_score"}


class TestRunQualityProbes:
    """The orchestrator that runs the enabled probes."""

    async def test_nothing_to_measure_means_no_probes(self, tmp_path: Path) -> None:
        outcomes = await quality_probes.run_quality_probes(tmp_path)

        assert outcomes == {}

    async def test_a_raising_probe_does_not_take_the_others_down(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        package = _package(tmp_path)
        monkeypatch.setattr(
            quality_probes, "_enabled_crackerjack_hooks", lambda: {"ruff-check"}
        )

        async def boom(
            _project_dir: Path, _targets: list[str]
        ) -> quality_probes.ProbeOutcome:
            raise RuntimeError("ruff exploded")

        monkeypatch.setitem(quality_probes._PROBE_RUNNERS, "ruff-check", boom)

        outcomes = await quality_probes.run_quality_probes(tmp_path)

        assert outcomes == {}
        assert package.exists()
