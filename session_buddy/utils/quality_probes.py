"""Read-only quality probes for the session-end assessment.

The Crackerjack CLI tier cannot supply metrics at session end. It sits
behind ``enable_crackerjack_fallback``, which is off by default; and
even with it on it runs ``crackerjack run`` under a 30-second budget
against a run that needs five to ten minutes. Its output would not
parse anyway: the parser session-buddy ships reads *bandit's* text
format (``>> Issue: [B602:...]``), while the security hook now emits
semgrep JSON.

These probes read each tool's native JSON instead. They write nothing,
they take seconds rather than minutes, and the findings are parsed with
Crackerjack's own parsers, so a probe finding means what the merge
gate's finding means.

The probe set follows Cracker's *enabled* hooks, so a tool Crackerjack
disables drops out of the assessment automatically -- gitleaks and
complexipy are both disabled today, which is why the probes use
betterleaks for secrets and pyscn for complexity.

Deliberately not probed:

* ``semgrep`` -- the SAST hook the merge gate runs. It needs ~50s on
  this fleet, which does not fit the session-end budget, and it finds
  nothing in session-buddy. Crackerjack's ``SemgrepJSONParser`` is
  ready for it if the budget ever allows.
* ``ruff --select S`` -- ruff's flake8-bandit rules are the fast
  equivalent of the retired bandit hook, but neither this repository
  nor mahavishnu enables the ``S`` ruleset, so switching them on would
  introduce hundreds of findings the repo has never enforced. That is
  a policy change, not a measurement.
* ``osv-scanner`` -- dependency vulnerabilities, a dimension the score
  has no slot for.
"""

from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Per-probe wall-clock budget. The whole assessment runs under a
# 32-second deadline (``_QUALITY_ASSESSMENT_DEADLINE_S``); a probe
# that overruns gives up its key rather than the assessment.
PROBE_TIMEOUT_S = 12.0

# Crackerjack's Priority -> the severity tier session-buddy's weight
# table is keyed by. Crackerjack collapses semgrep's HIGH into
# CRITICAL, so the mapping is deliberately coarse.
_TIER_BY_PRIORITY = {
    "critical": "HIGH",
    "high": "MEDIUM",
    "medium": "LOW",
    "low": "LOW",
}

# Directory names never worth measuring.
_SKIP_DIRS = frozenset(
    {".git", ".venv", "venv", "node_modules", ".cache", "__pycache__", "build", "dist"}
)


@dataclass(frozen=True)
class ProbeOutcome:
    """One probe's result.

    ``score`` is ``None`` when the probe could not measure anything --
    the tool was missing, it timed out, or there was nothing to score.
    ``None`` means "not measured", which is not the same as zero.
    """

    tool: str
    score: float | None
    findings: int
    detail: str = ""


@dataclass(frozen=True)
class _Probe:
    """A probe, named after the Crackerjack hook it mirrors."""

    hook: str
    key: str
    parser: str


# The probes, in the order they feed the score. Each mirrors a
# Crackerjack hook's command with the writing parts removed.
_PROBES: tuple[_Probe, ...] = (
    _Probe(hook="ruff-check", key="lint_score", parser="ruff"),
    _Probe(hook="pyscn", key="complexity_score", parser="pyscn"),
    _Probe(hook="betterleaks", key="security_score", parser="betterleaks"),
)


def _package_dir(project_dir: Path) -> Path | None:
    """The importable package inside the project, if there is one.

    The probes scan the package, not the whole repository -- which is
    what the merge gate scans too (Crackerjack's target list is the
    package plus the optional scripts/ and examples/ directories). It
    matters twice over: the gate's rules are the package's rules, and
    a whole-tree scan pulls in the test suite, where the repository's
    own configuration does not apply.

    A directory named after the project wins over any other package
    directory, so a repository that also ships a ``tests`` package
    resolves to the code, not the tests.

    Returning ``None`` also keeps the probes out of unit tests: they
    use an empty temporary directory, and there is nothing there to
    measure.
    """
    try:
        entries = list(project_dir.iterdir())
    except OSError:
        return None
    candidates: list[Path] = []
    loose_file = False
    for entry in entries:
        if entry.name in _SKIP_DIRS or entry.name.startswith("."):
            continue
        if entry.is_file():
            loose_file = loose_file or entry.suffix == ".py"
            continue
        if not entry.is_dir():
            continue
        if (entry / "__init__.py").exists():
            candidates.append(entry)
            continue
        # src/ layouts keep the package one level down.
        try:
            children = list(entry.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_dir() and (child / "__init__.py").exists():
                candidates.append(child)
    for candidate in candidates:
        if candidate.name == project_dir.name:
            return candidate
    for candidate in candidates:
        if candidate.name not in {"tests", "test", "docs", "doc", "examples"}:
            return candidate
    # No package directory: a project that is a single module or a
    # flat script set. The whole directory is then the target.
    return project_dir if loose_file else None


def _scan_targets(project_dir: Path, package_dir: Path) -> list[str]:
    """The directories to scan: the package, plus optional extras.

    Mirrors Cracker's own target list -- the package, then scripts/
    and examples/ when they exist.

    Each target is resolved to an absolute path, and a target whose
    name begins with a dash is refused. A path is an argument, and an
    argument that reads like an option is an option: without this, a
    directory called ``--output-format`` would smuggle a flag into a
    tool's argv. Absolute paths cannot begin with a dash, so resolving
    is the fix and the refusal is the belt to its braces.
    """
    targets = [package_dir]
    for extra in ("scripts", "examples"):
        candidate = project_dir / extra
        if candidate.is_dir():
            targets.append(candidate)
    resolved: list[str] = []
    for target in targets:
        absolute = target.resolve()
        if absolute.name.startswith("-"):
            raise ValueError(
                f"refusing to scan a path that reads like an option: {absolute}"
            )
        resolved.append(str(absolute))
    return resolved


def _crackerjack_command(hook: str, project_dir: Path) -> list[str] | None:
    """Cracker's own command for a hook, or None when it has none.

    The probes start from the gate's command so that a finding means
    what the gate's finding means: the same binary, the same
    configuration, the same flags -- minus the parts that write.
    """
    try:
        from crackerjack.config.tool_commands import get_tool_command

        return list(get_tool_command(hook, project_dir))
    except (ImportError, KeyError, OSError) as exc:
        logger.warning("no crackerjack command for %s: %r", hook, exc)
        return None


def _enabled_crackerjack_hooks() -> set[str]:
    """The hooks Crackerjack actually runs.

    A hook that is disabled in Crackerjack is not measured here either:
    the session-end score should say what the gate says.
    """
    try:
        from crackerjack.config.hooks import COMPREHENSIVE_HOOKS, FAST_HOOKS
    except ImportError:
        return {p.hook for p in _PROBES}
    return {
        h.name
        for h in (*FAST_HOOKS, *COMPREHENSIVE_HOOKS)
        if h.auto_run and not h.disabled
    }


async def _run_tool(argv: list[str], cwd: Path, timeout: float) -> tuple[str, int]:
    """Run a read-only tool and return its stdout and exit code."""
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise
    return stdout.decode("utf-8", errors="replace"), proc.returncode or 0


def _score_from_findings(findings: list[Any]) -> float:
    """100 minus the severity-tier penalty, floored at zero.

    Same arithmetic the merge gate uses (``_calculate_lint_metrics`` and
    ``_calculate_security_metrics``): a penalty table keyed by tier,
    summed over the findings.
    """
    from session_buddy.crackerjack_integration import SEVERITY_TIER_WEIGHTS

    penalty = sum(
        SEVERITY_TIER_WEIGHTS.get(_TIER_BY_PRIORITY.get(f.severity.value, "LOW"), 1)
        for f in findings
    )
    return round(max(0.0, 100.0 - penalty), 2)


def _parse_findings(tool: str, output: str) -> list[Any]:
    """Parse a tool's JSON with Crackerjack's registered parser."""
    from crackerjack.parsers.factory import ParserFactory

    return ParserFactory().parse_with_validation(tool, output)


async def _probe_lint(project_dir: Path, targets: list[str]) -> ProbeOutcome:
    """Lint, from ruff using the repository's own configuration.

    Crackerjack's ruff-check command adds ``--fix`` -- it rewrites
    files -- so that is dropped; everything else, including the
    universal per-file ignores the gate applies to scripts/ and
    examples/, is kept. The probe therefore sees the same findings the
    gate would, without the gate's writes.
    """
    command = _crackerjack_command("ruff-check", project_dir)
    if command is None or len(command) < 3:
        return ProbeOutcome("ruff-check", None, 0, "no crackerjack ruff command")
    inline = ""
    if "--config" in command:
        inline = command[command.index("--config") + 1]
    argv = [*command[:3], "check", "--output-format", "json", "--no-cache"]
    if inline:
        argv += ["--config", inline]
    # ``--`` ends the options, so a path can never be read as a flag.
    argv += ["--", *targets]
    try:
        stdout, _rc = await _run_tool(argv, project_dir, PROBE_TIMEOUT_S)
    except (TimeoutError, OSError) as exc:
        return ProbeOutcome("ruff-check", None, 0, f"ruff failed: {exc!r}")
    try:
        findings = _parse_findings("ruff", stdout)
    except Exception as exc:  # noqa: BLE001 - a parse failure is a missing metric
        logger.warning("ruff probe output did not parse: %r", exc)
        return ProbeOutcome("ruff-check", None, 0, "ruff output did not parse")
    return ProbeOutcome("ruff-check", _score_from_findings(findings), len(findings))


async def _probe_complexity(project_dir: Path, targets: list[str]) -> ProbeOutcome:
    """Complexity, from pyscn over every function.

    The score is the line-weighted average cyclomatic complexity, which
    is the contract ``_calculate_complexity_metrics`` already defines --
    a 2,000-line file is not averaged away by a 50-line script. Two
    changes to Cracker's command: the report goes to stdout instead of
    ``.pyscn/reports/``, and the threshold drops to 1 so the average
    covers every function rather than only the ones over it.
    """
    command = _crackerjack_command("pyscn", project_dir)
    if command is None:
        return ProbeOutcome("pyscn", None, 0, "no crackerjack pyscn command")
    argv = [
        command[0],
        "analyze",
        "--select",
        "complexity",
        "--json",
        "--output",
        "-",
        "--min-complexity",
        "1",
        # ``--`` ends the options, so a path can never be read as a flag.
        "--",
        *targets,
    ]
    try:
        stdout, _rc = await _run_tool(argv, project_dir, PROBE_TIMEOUT_S)
    except (TimeoutError, OSError) as exc:
        return ProbeOutcome("pyscn", None, 0, f"pyscn failed: {exc!r}")
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        return ProbeOutcome("pyscn", None, 0, f"pyscn output unreadable: {exc!r}")

    functions = (payload.get("complexity") or {}).get("functions") or []
    if not isinstance(functions, list) or not functions:
        return ProbeOutcome("pyscn", 100.0, 0, "no functions measured")

    from session_buddy.crackerjack_integration import _complexity_score_from_avg

    total_lines = 0
    weighted = 0.0
    for entry in functions:
        if not isinstance(entry, dict):
            continue
        try:
            complexity = float((entry.get("metrics") or {}).get("complexity", 0.0))
            start = int(entry.get("start_line", 0))
            end = int(entry.get("end_line", start))
        except TypeError, ValueError:
            continue
        lines = max(1, end - start + 1)
        total_lines += lines
        weighted += lines * complexity
    if not total_lines:
        return ProbeOutcome("pyscn", 100.0, 0, "no functions measured")
    average = weighted / total_lines
    return ProbeOutcome(
        "pyscn",
        round(_complexity_score_from_avg(average), 2),
        len(functions),
        f"average complexity {average:.1f} over {len(functions)} functions",
    )


async def _probe_security(project_dir: Path, targets: list[str]) -> ProbeOutcome:
    """Secrets, from betterleaks over the package.

    ``betterleaks dir`` scans a tree; a history scan would say nothing
    about the state the session ends in. Two changes to Cracker's
    command: the scan is the package rather than the whole repository
    (which includes ``.git``, and takes minutes), and the report goes
    to a temporary file rather than into ``.cache/``.

    No ``--`` separator here: betterleaks takes its path in a fixed
    slot right after ``dir``, and it reads everything after a ``--`` as
    a path -- so a separator would turn ``--report-format`` into a
    directory to scan. The path is absolute (so it cannot read as a
    flag) and it sits before every option, which is the position
    betterleaks parses as the path.
    """
    command = _crackerjack_command("betterleaks", project_dir)
    if command is None:
        return ProbeOutcome(
            "betterleaks", None, 0, "no crackerjack betterleaks command"
        )
    with tempfile.TemporaryDirectory(prefix="sb-quality-probe-") as tmp:
        report = Path(tmp) / "betterleaks-report.json"
        argv = [
            command[0],
            "dir",
            targets[0],
            "--report-format",
            "json",
            "--report-path",
            str(report),
        ]
        try:
            await _run_tool(argv, project_dir, PROBE_TIMEOUT_S)
        except (TimeoutError, OSError) as exc:
            return ProbeOutcome("betterleaks", None, 0, f"betterleaks failed: {exc!r}")
        try:
            payload = report.read_text(encoding="utf-8")
        except OSError as exc:
            return ProbeOutcome(
                "betterleaks", None, 0, f"betterleaks report unreadable: {exc!r}"
            )
    if not payload.strip():
        return ProbeOutcome("betterleaks", 100.0, 0, "no leaks found")
    try:
        findings = _parse_findings("betterleaks", payload)
    except Exception as exc:  # noqa: BLE001 - a parse failure is a missing metric
        logger.warning("betterleaks probe output did not parse: %r", exc)
        return ProbeOutcome("betterleaks", None, 0, "betterleaks output did not parse")
    return ProbeOutcome("betterleaks", _score_from_findings(findings), len(findings))


_PROBE_RUNNERS = {
    "ruff-check": _probe_lint,
    "pyscn": _probe_complexity,
    "betterleaks": _probe_security,
}


def _selected_probes() -> list[_Probe]:
    """The probes Crackerjack's enabled hooks call for.

    A hook Crackerjack disables is not measured here either: the
    session-end score should say what the gate says.
    """
    enabled = _enabled_crackerjack_hooks()
    return [p for p in _PROBES if p.hook in enabled]


async def run_quality_probes(project_dir: Path) -> dict[str, ProbeOutcome]:
    """Run every enabled probe and report what each one measured.

    Probes are independent, so they run concurrently: the three of them
    together take about five seconds.
    """
    package_dir = _package_dir(project_dir)
    if package_dir is None:
        return {}
    targets = _scan_targets(project_dir, package_dir)
    selected = _selected_probes()
    if not selected:
        logger.info("no quality probes enabled by crackerjack's hook set")
        return {}
    outcomes = await asyncio.gather(
        *(_PROBE_RUNNERS[probe.hook](project_dir, targets) for probe in selected),
        return_exceptions=True,
    )
    measured: dict[str, ProbeOutcome] = {}
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            logger.warning("quality probe raised: %r", outcome)
            continue
        measured[outcome.tool] = outcome
        logger.info(
            "quality probe %s: score=%s findings=%d %s",
            outcome.tool,
            outcome.score,
            outcome.findings,
            outcome.detail,
        )
    return measured


def probe_scores(outcomes: dict[str, ProbeOutcome]) -> dict[str, float]:
    """Map probe outcomes onto the scoring keys.

    Only measured probes contribute; a probe that could not measure
    leaves its key absent, which the scorer reads as "not measured".
    """
    scores: dict[str, float] = {}
    for probe in _PROBES:
        outcome = outcomes.get(probe.hook)
        if outcome is not None and outcome.score is not None:
            scores[probe.key] = outcome.score
    return scores


__all__ = [
    "PROBE_TIMEOUT_S",
    "ProbeOutcome",
    "probe_scores",
    "run_quality_probes",
]
