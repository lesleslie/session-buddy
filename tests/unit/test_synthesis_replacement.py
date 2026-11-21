from __future__ import annotations

import importlib.util
import inspect
import sys
import types
from pathlib import Path


def _load_quality_scoring_module():
    """Load ``quality_scoring`` in isolation, leaving ``sys.modules`` untouched.

    The isolated copy is registered under a PRIVATE name while it executes
    (``@dataclass`` resolves ``cls.__module__`` through ``sys.modules``), and
    that name is popped afterwards. The canonical entries are snapshotted and
    restored.

    Why this matters: this loader used to register the copy under the
    canonical ``session_buddy.utils.quality_scoring`` name and leave a stub
    ``session_buddy.crackerjack_integration`` behind. Both outlived
    collection. The canonical replacement split the identity of
    ``quality_scoring`` away from the alias that
    ``session_buddy/utils/quality_utils_v2.py`` installs (the shim captures
    the module object at ITS import time), so
    ``test_compatibility_shims.py`` saw two different objects that shared a
    file path. The leftover crackerjack stub was purged by the conftest's
    autouse fixture, which re-imported the real module -- and a re-import
    produces a NEW ``CrackerjackIntegration`` class, so the class identity
    that ``test_crackerjack_integration.py`` binds at import time no longer
    matched, failing two isinstance checks.
    """
    saved = {
        name: sys.modules.get(name)
        for name in (
            "session_buddy.utils",
            "session_buddy.utils.quality_score_parser",
            "session_buddy.crackerjack_integration",
        )
    }
    try:
        package_name = "session_buddy.utils"
        if package_name not in sys.modules:
            package = types.ModuleType(package_name)
            package.__path__ = [
                str(Path(__file__).resolve().parents[2] / "session_buddy" / "utils"),
            ]
            sys.modules[package_name] = package

        parser_module = types.ModuleType("session_buddy.utils.quality_score_parser")
        parser_module._extract_quality_scores = lambda *args, **kwargs: []
        parser_module._generate_quality_trend_recommendations = (
            lambda *args, **kwargs: []
        )
        sys.modules["session_buddy.utils.quality_score_parser"] = parser_module

        crackerjack_module = types.ModuleType("session_buddy.crackerjack_integration")

        async def get_quality_metrics_history(*args, **kwargs):
            return []

        crackerjack_module.get_quality_metrics_history = get_quality_metrics_history
        sys.modules["session_buddy.crackerjack_integration"] = crackerjack_module

        module_path = (
            Path(__file__).resolve().parents[2]
            / "session_buddy"
            / "utils"
            / "quality_scoring.py"
        )
        spec = importlib.util.spec_from_file_location(
            "_session_buddy_utils_quality_scoring_isolated",
            module_path,
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        # Register under the private name only, never the canonical one.
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        sys.modules.pop(spec.name, None)
        return module
    finally:
        for name, original in saved.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original


qs = _load_quality_scoring_module()


def test_synthesis_replacement_emits_none_values() -> None:
    """Synthesis emits explicit unavailable markers, never perfect scores."""
    result = qs._create_fallback_metrics()
    assert result["code_coverage"] is None
    assert result["lint_score"] is None
    assert result["security_score"] is None
    assert result["complexity_score"] is None
    assert result["unavailable"] is True


def test_synthesis_replacement_does_not_emit_perfect_scores() -> None:
    """Regression guard: no key synthesizes 100."""
    result = qs._create_fallback_metrics()
    for key in ("code_coverage", "lint_score", "security_score", "complexity_score"):
        assert result[key] != 100, f"{key} unexpectedly synthesized as 100"


def test_synthesis_drops_coverage_pct_parameter() -> None:
    """API cleanup: legacy coverage_pct parameter is removed."""
    sig = inspect.signature(qs._create_fallback_metrics)
    assert "coverage_pct" not in sig.parameters
