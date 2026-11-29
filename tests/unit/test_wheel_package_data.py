"""Guard: the wheel ships every file the package needs at run time.

The wheel's file selection is the product of two filters: the
``.gitignore`` and hatchling's own default selection of the package
directory. A file that ``.gitignore`` names is dropped **silently** --
the build succeeds and the file is simply absent from the installed
package.

The fleet-wide shared ``data/`` rule matched the package's own
``session_buddy/data/`` directory, so
``session_buddy/data/intent_patterns.yaml`` never reached the wheel.
That is not hypothetical: ``session_buddy/core/intent_detector.py``
reads it relative to the installed package, so an installed
session-buddy logged "Intent patterns file not found" and fell back to
its built-in defaults.

The rule bit twice, which is why the gap survived. ``git`` does not
honour an ignore rule against a file that is already tracked, so the
YAML stayed in the index and looked fine in ``git ls-files``. Hatchling
applies the ignore patterns without consulting the index, so the build
dropped it. A source checkout -- what CI and every developer runs --
found the file on disk, so only an install ever saw the gap.

This test compares the files in the source tree with the files the
wheel *would* ship, and fails on any difference that is not bytecode.
The next runtime data file therefore has to be declared -- in
``.gitignore`` -- instead of disappearing.

Nothing here builds a wheel: hatchling's file selection is the same
computation the build performs, so the assertion is about the wheel's
contents without paying for a build.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("hatchling", reason="hatchling is the build backend")

from hatchling.builders.wheel import WheelBuilder

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_ROOT = "session_buddy"


def _wheel_files() -> set[str]:
    """The repository-relative paths the wheel would ship."""
    builder = WheelBuilder(str(REPO_ROOT))
    return {included.distribution_path for included in builder.recurse_included_files()}


def _source_files() -> set[str]:
    """The repository-relative paths of every source file in the package."""
    root = REPO_ROOT / PACKAGE_ROOT
    return {
        str(path.relative_to(REPO_ROOT))
        for path in root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }


def test_every_source_file_is_shipped() -> None:
    """No source file in the package tree may fall out of the wheel.

    Only byte-compiled output is excluded, and it is excluded by
    hatchling itself rather than by a rule that could also catch a real
    file.
    """
    shipped = _wheel_files()
    source = _source_files()

    missing = sorted(source - shipped)
    assert missing == [], (
        "these files are in the source tree but not in the wheel. Either "
        ".gitignore excludes them -- in which case the rule needs a "
        "repo-local negation if the file is package data -- or they are "
        "deliberate exclusions that need a reason here: "
        f"{missing}"
    )


def test_the_intent_patterns_file_is_shipped() -> None:
    """The intent detector's pattern file must ship.

    ``session_buddy/core/intent_detector.py`` resolves it relative to
    the installed package, so its absence is a runtime warning and a
    silent fallback to the built-in defaults -- which is why only a
    test that looks at the wheel's contents can catch it.
    """
    shipped = _wheel_files()
    assert "session_buddy/data/intent_patterns.yaml" in shipped, (
        "the intent detector's pattern file is not in the wheel; an "
        "installed session-buddy silently falls back to default patterns"
    )


def test_the_package_data_directory_is_shipped() -> None:
    """``session_buddy/data/`` is a tracked directory, so it must ship.

    The fleet-wide shared ``data/`` ignore rule matches it by name, and
    hatchling honours .gitignore when selecting wheel files. The
    repository-local negation below the shared block is what keeps it in.
    """
    shipped = _wheel_files()
    data_files = sorted(p for p in shipped if p.startswith("session_buddy/data/"))
    assert data_files, (
        "session_buddy/data/ is a tracked directory but is not in the "
        "wheel; the shared `data/` gitignore rule excludes it from every "
        "build"
    )


def test_the_gitignore_negation_survives_the_shared_block() -> None:
    """The negation has to live outside the shared block.

    ``crackerjack gitignore sync`` replaces the block between the
    ``bodai-shared-gitignore`` markers wholesale. A negation inside it
    would be overwritten on the next publish.
    """
    ignore_text = (REPO_ROOT / ".gitignore").read_text()

    start = ignore_text.find("# >>> bodai-shared-gitignore >>>")
    end = ignore_text.find("# <<< bodai-shared-gitignore <<<")
    assert start != -1 and end != -1, "the shared gitignore block is missing"

    outside = ignore_text[:start] + ignore_text[end:]
    assert "!session_buddy/data/" in outside, (
        "the `!session_buddy/data/` negation must sit outside the shared "
        "gitignore block, or `crackerjack gitignore sync` overwrites it"
    )
