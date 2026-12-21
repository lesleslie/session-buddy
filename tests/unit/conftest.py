"""Unit test conftest that unmocks settings.

This ensures tests in tests/unit/ get real SessionMgmtSettings
instead of the mocked version from tests/conftest.py.
"""

from __future__ import annotations

import hashlib
import os

from pathlib import Path
from unittest.mock import patch, Mock, MagicMock
import pytest

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _deterministic_embedding(text: str) -> list[float]:
    """Generate a deterministic canonical-width vector from text.

    The vector combines whole-word and 3-character n-gram features so
    that:
    - Identical inputs produce identical vectors
    - Texts that share whole words (e.g. "database") AND share character
      n-grams (e.g. "async" and "async/await" both contain "asy",
      "syn", "ync") have high cosine similarity
    - Texts that share nothing have low similarity

    Properties:
    - Deterministic: same input always produces the same vector
    - Bags-of-features so shared words/n-grams lift similarity
    - ``DEFAULT_EMBEDDING_DIM`` dimensions, roughly half-positive
      half-negative

    The width MUST track ``DEFAULT_EMBEDDING_DIM``: this stub stands in
    for the HTTP embedding providers, and a vector whose width differs
    from the ``FLOAT[N]`` column it is bound into raises a DuckDB
    ``ConversionException``.
    """
    import re

    # Normalize: lowercase, strip non-alphanumeric
    normalized = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    if not normalized:
        return [0.0] * DEFAULT_EMBEDDING_DIM

    from collections import Counter
    # Combine whole words + 3-char n-grams
    tokens = normalized.split()
    features: list[str] = []
    for token in tokens:
        features.append(f"w:{token}")
        for i in range(len(token) - 2):
            features.append(f"n:{token[i:i+3]}")
    feature_counts = Counter(features)

    vec = [0.0] * DEFAULT_EMBEDDING_DIM
    for feat, count in feature_counts.items():
        digest = hashlib.sha256(feat.encode("utf-8")).digest()  # 32 bytes
        for i in range(8):
            offset = (digest[i % 32] + i) % DEFAULT_EMBEDDING_DIM
            sign = 1.0 if digest[(i + 16) % 32] % 2 == 0 else -1.0
            vec[offset] += sign * float(count)
    return vec


@pytest.fixture(autouse=True)
def _restore_process_cwd():
    """Keep the process cwd valid, and at the repo root, across the session.

    ``SessionLifecycleManager._setup_working_directory`` and
    ``checkpoint_session`` call ``os.chdir()``. When a test points them at a
    ``tempfile.TemporaryDirectory()`` that is removed on scope exit, the
    process is left with a cwd that no longer exists -- ``os.getcwd()`` then
    raises ``FileNotFoundError`` for every later test in the session.

    Snapshot the cwd before each test and restore it afterwards; if the cwd
    has been deleted, fall back to the repository root.
    """
    try:
        original = Path.cwd()
    except FileNotFoundError:
        original = _REPO_ROOT
    yield
    try:
        current = Path.cwd()
    except FileNotFoundError:
        current = None
    if current is None or current != original:
        try:
            os.chdir(original)
        except OSError:
            os.chdir(_REPO_ROOT)


@pytest.fixture(autouse=True)
def _stub_embedding_provider(monkeypatch: pytest.MonkeyPatch):
    """Auto-stub the HTTP embedding providers so unit tests don't need a live service.

    Tests that need to assert the "no providers" path can simply clear the
    monkeypatch.setattr themselves inside the test (or pass
    ``clear_embedding_provider=True`` — currently unimplemented, this
    fixture provides a default-success path).

    Tests that need a *specific* embedding (e.g. an empty list, or an
    exception) can re-monkeypatch `_try_http_embedding_providers` inside
    their own test; the inner ``monkeypatch.setattr`` takes precedence
    and is reverted on teardown.

    The module-level embedding cache is cleared before and after the test
    so cache state from one test does not bleed into another.
    """
    from session_buddy.reflection import embeddings as embeddings_module
    from session_buddy.reflection.embeddings import clear_embedding_cache

    async def fake_try(text: str, width: int | None = None) -> list[float]:
        target = DEFAULT_EMBEDDING_DIM if width is None else width
        if target == DEFAULT_EMBEDDING_DIM:
            return _deterministic_embedding(text)
        return [0.0] * target

    # Only stub if the test isn't already monkeypatching it
    if not isinstance(
        getattr(embeddings_module, "_try_http_embedding_providers", None),
        (MagicMock,),
    ):
        monkeypatch.setattr(
            embeddings_module, "_try_http_embedding_providers", fake_try
        )
    clear_embedding_cache()
    yield
    clear_embedding_cache()


@pytest.fixture
async def adapter_with_vss(tmp_path):
    """ReflectionDatabaseAdapterOneiric with embeddings + VSS enabled.

    Embeddings: the autouse `_stub_embedding_provider` fixture above
    patches `_try_http_embedding_providers` to return deterministic
    canonical-width vectors from a text hash. No HTTP, no model loading.

    VSS: requires DuckDB's `vss` community extension for
    `array_cosine_similarity()`. Skips if install/load fails (matches
    `duckdb_connection` skip semantics).

    Used by `TestProjectScopedSearch.test_vector_search_filters_by_project`
    to exercise the vector-search SQL branch in `search_conversations`.
    """
    from session_buddy.adapters.settings import ReflectionAdapterSettings
    from tests.conftest import _cleanup_db, _get_reflection_database_class

    settings = ReflectionAdapterSettings(
        database_path=tmp_path / "test_vss.duckdb",
        collection_name="default",
        embedding_dim=DEFAULT_EMBEDDING_DIM,
        distance_metric="cosine",
        enable_embeddings=True,  # stubbed by autouse _stub_embedding_provider
        enable_vss=True,
        threads=1,
        memory_limit="512MB",
    )
    adapter = _get_reflection_database_class()(settings=settings)
    await adapter.initialize()
    try:
        adapter.conn.execute("INSTALL vss; LOAD vss;")
    except Exception as exc:  # pragma: no cover - environment-dependent
        await _cleanup_db(adapter)
        pytest.skip(f"duckdb-vss extension unavailable: {exc}")
    yield adapter
    await _cleanup_db(adapter)


@pytest.fixture(autouse=True)
def unmock_settings():
    """Undo the mock_settings patch from tests/conftest.py BEFORE test runs.

    The root conftest.py has an autouse=True mock_settings fixture that
    patches SessionBuddySettings at module level. We need to restore
    the real class so that unit tests can test actual settings behavior.
    """
    import sys

    settings_module = sys.modules.get("session_buddy.settings")
    if settings_module is None:
        yield
        return

    # Get the real SessionBuddySettings from the settings module itself
    real_class = settings_module.SessionBuddySettings

    # Check if it's been mocked (look for Mock attributes)
    is_mock = isinstance(real_class, (Mock, MagicMock))

    if is_mock:
        # Need to import and restore the real class
        import importlib

        # Reload the existing module so the mocked attribute is replaced with
        # the real class without forcing a second NumPy extension import.
        FreshModule = importlib.reload(settings_module)
        FreshClass = FreshModule.SessionBuddySettings
        settings_module.SessionBuddySettings = FreshClass
        settings_module._settings = None

    yield

    # No cleanup needed - each test gets fresh import via cache clearing


@pytest.fixture
def real_settings(tmp_path):
    """Provide real SessionBuddySettings instance for testing.

    Uses tmp_path to provide unique data/log directories per test
    to avoid conflicts. Migrated from the legacy flat-shape
    SessionMgmtSettings fixture per the oneiric-substrate umbrella
    Phase 2 (2026-10-18): the new schema nests these fields under
    paths (data_dir, log_dir, log_file_path) and database (path).
    """
    from pathlib import Path
    from session_buddy.settings import SessionBuddySettings, PathsConfig, DatabaseConfig

    test_data_dir = tmp_path / "data"
    test_data_dir.mkdir(exist_ok=True)
    test_log_dir = tmp_path / "logs"
    test_log_dir.mkdir(exist_ok=True)

    return SessionBuddySettings(
        paths=PathsConfig(
            data_dir=test_data_dir,
            log_dir=test_log_dir,
            log_file_path=test_log_dir / "test.log",
        ),
        database=DatabaseConfig(
            path=test_data_dir / "test.duckdb",
        ),
    )


def _reset_unit_module_state() -> None:
    """Purge session_buddy / mcp_common stubs and re-attach real packages.

    A safety net for test files that install their own stubs via
    ``sys.modules`` at module load time, leaving the stub in place
    when the next test file's import runs.
    """
    import sys
    # Inline the purge logic (don't import from tests.conftest to avoid
    # sys.modules side effects during conftest collection).
    for name in list(sys.modules):
        if (
            name != "session_buddy"
            and not name.startswith("session_buddy.")
            and not name.startswith("mcp_common")
        ):
            continue
        module = sys.modules.get(name)
        if module is None:
            continue
        module_file = getattr(module, "__file__", None)
        module_path_attr = getattr(module, "__path__", None)
        # Use length-based check for __path__ to avoid the KeyError that
        # _NamespacePath.__eq__ can raise on namespace packages.
        is_empty_path = False
        if module_path_attr is not None:
            try:
                is_empty_path = len(module_path_attr) == 0
            except (TypeError, KeyError):
                is_empty_path = False
        is_stub = module_file is None and (
            module_path_attr is None or is_empty_path
        )
        is_orphan = module_file is None and module_path_attr is None
        if is_stub or is_orphan:
            # Use pop() rather than del to be safe against a parallel
            # fixture teardown that may have already removed the entry
            # from sys.modules while we iterate.
            sys.modules.pop(name, None)
        # Also catch synthetic packages installed via
        # ``types.ModuleType(name); module.__path__ = [str(real_path)]``
        # (no ``__file__`` but with a real ``__path__``). These look
        # like legitimate packages to the heuristic above but are in
        # fact stubs. The trigger: ``__file__`` is None AND the
        # module is not a sub-module of a real package.
        elif module_file is None and not name.endswith(".conftest"):
            sys.modules.pop(name, None)

    # Defensive: re-import session_buddy.core from disk if it's missing
    # or is a stub (no __file__). This handles module-level stubs like
    # those installed by ``test_mcp_quality_scorer.py``'s
    # ``_ensure_package`` call, which leave ``session_buddy.core`` as a
    # fake module with ``__path__`` set but no real attributes.
    core = sys.modules.get("session_buddy.core")
    if core is None or getattr(core, "__file__", None) is None:
        sys.modules.pop("session_buddy.core", None)
        try:
            import session_buddy.core  # noqa: F401
        except ImportError:
            pass

    _re_attach_runtime_snapshots_submodule()


def pytest_pycollect_makemodule(module_path, parent):
    """Reset module state while building each test module collector.

    In pytest 8 this hook fires for every file in a directory up front,
    before any of them is imported, so it cannot on its own protect
    module N+1 from a stub installed at module scope by module N. The
    per-import protection lives in :func:`pytest_collectstart`.
    """
    _reset_unit_module_state()


def pytest_collectstart(collector):
    """Purge stubs immediately before each test module is imported.

    ``pytest_collectstart`` fires right before ``collector.collect()``,
    which for a :class:`pytest.Module` is what performs the import.
    This is the only hook guaranteed to run *between* consecutive test
    module imports, so it is where the stub purge must happen.
    """
    if isinstance(collector, pytest.Module):
        _reset_unit_module_state()


# Submodules of ``session_buddy.utils`` that the conftest must
# re-attach as parent-package attributes before each test. Tests use
# string-form ``monkeypatch.setattr("session_buddy.utils.X.Y", ...)``;
# when a prior test (e.g. ``test_database_tools.py``) caused
# ``session_buddy.utils`` to be re-imported, the freshly imported
# package object has no ``X`` attribute and the monkeypatch call
# raises ``AttributeError``. These helpers do the re-attach with
# direct imports (no dynamic ``importlib.import_module``) to keep
# static-analysis warnings at bay.


def _re_attach_runtime_snapshots_submodule() -> None:
    """Re-attach ``runtime_snapshots`` as an attribute on the real parent.

    The conftest's autouse ``restore_session_buddy_modules`` fixture
    purges ``session_buddy.utils`` from ``sys.modules`` between tests
    when it appears to be a stub. After such a purge, the real
    ``session_buddy.utils`` package will be reloaded on the next
    access, but its ``__init__.py`` does not eagerly import the
    ``runtime_snapshots`` submodule (it is only used via lazy
    import inside functions). String-form ``monkeypatch.setattr(
    "session_buddy.utils.runtime_snapshots.X", ...)`` in the core
    snapshot tests then fails because ``session_buddy.utils`` has no
    ``runtime_snapshots`` attribute.

    This function forces the import of ``runtime_snapshots`` (and
    the rest of the ``session_buddy.utils`` package) so the parent
    attribute chain is intact for the duration of the test.
    """
    import sys  # noqa: PLC0415

    utils_pkg = sys.modules.get("session_buddy.utils")
    if utils_pkg is None:
        try:
            import session_buddy.utils  # noqa: PLC0415, F401
        except Exception:
            return
        utils_pkg = sys.modules.get("session_buddy.utils")

    if utils_pkg is None or hasattr(utils_pkg, "runtime_snapshots"):
        return

    try:
        import session_buddy.utils.runtime_snapshots  # noqa: PLC0415, F401
    except Exception:
        return

    rt_snapshots = sys.modules.get("session_buddy.utils.runtime_snapshots")
    if rt_snapshots is not None:
        utils_pkg.runtime_snapshots = rt_snapshots


def _re_attach_git_worktrees_submodule() -> None:
    """Re-attach ``git_worktrees`` as an attribute on ``session_buddy.utils``.

    Tests in :mod:`tests.unit.test_git_operations` use string-form
    ``monkeypatch.setattr("session_buddy.utils.git_worktrees.X", ...)`` to
    patch subprocess calls. When a prior test (notably
    ``test_database_tools.py``'s module-scoped ``_isolated_stubs`` fixture)
    caused ``session_buddy.utils`` to be re-imported, the freshly
    imported package object has no ``git_worktrees`` attribute and the
    monkeypatch call raises
    ``AttributeError: module 'session_buddy.utils' has no attribute 'git_worktrees'``.

    This function forces the import of ``git_worktrees`` so the parent
    attribute chain is intact for the duration of the test.
    """
    import sys  # noqa: PLC0415

    utils_pkg = sys.modules.get("session_buddy.utils")
    if utils_pkg is None:
        try:
            import session_buddy.utils  # noqa: PLC0415, F401
        except Exception:
            return
        utils_pkg = sys.modules.get("session_buddy.utils")

    if utils_pkg is None or hasattr(utils_pkg, "git_worktrees"):
        return

    try:
        import session_buddy.utils.git_worktrees  # noqa: PLC0415, F401
    except Exception:
        return

    git_worktrees = sys.modules.get("session_buddy.utils.git_worktrees")
    if git_worktrees is not None:
        utils_pkg.git_worktrees = git_worktrees


def pytest_runtest_setup(item):
    """Re-attach lazy submodules as parent-package attributes before each test.

    Belt-and-suspenders safety net: the ``pytest_pycollect_makemodule``
    hook above runs at collection time, but Python's import machinery
    can re-execute a parent package's ``__init__.py`` between
    collection and test execution (e.g. when a conftest fixture
    imports it or a previous test reloaded the package). This hook
    fires immediately before each test, so the lazily-imported
    submodules below are guaranteed present on the parent package for
    the duration of the test. Without this, string-form
    ``monkeypatch.setattr("session_buddy.utils.X.Y", ...)`` calls in
    tests like ``test_git_operations.py`` fail with
    ``AttributeError: module 'session_buddy.utils' has no attribute 'X'``
    when run after ``test_database_tools.py``.
    """
    _re_attach_utils_to_session_buddy()
    _re_attach_memory_submodules()
    _re_attach_runtime_snapshots_submodule()
    _re_attach_git_worktrees_submodule()


def _re_attach_utils_to_session_buddy() -> None:
    """Re-attach common submodules as attributes on ``session_buddy``.

    Several tests (e.g. ``test_logging.py``, ``test_instance_managers.py``,
    ``test_messaging.py``, ``test_quality_scoring_helpers.py``,
    ``test_tool_wrapper.py``) install a stub ``session_buddy`` package in
    ``sys.modules`` at module load time. The conftest's
    ``_purge_session_buddy_stubs`` hook removes those stubs at collection
    time, but subsequent test code (e.g. a teardown that re-imports
    ``session_buddy.core``) re-loads the real ``session_buddy`` package
    without the lazily-imported submodule attributes. String-form
    ``monkeypatch.setattr("session_buddy.X.Y", ...)`` then fails with
    ``AttributeError: module 'session_buddy' has no attribute 'X'``
    because the freshly imported ``session_buddy`` package object has no
    ``X`` attribute even though ``session_buddy.X`` is in ``sys.modules``.

    This helper forces an import of ``session_buddy.utils``,
    ``session_buddy.memory``, and ``session_buddy.config`` (or attaches
    the already-cached copy) so the parent attribute chain is intact.
    """
    import sys  # noqa: PLC0415

    sb_pkg = sys.modules.get("session_buddy")
    if sb_pkg is None or getattr(sb_pkg, "__file__", None) is None:
        return

    for submodule_name in ("utils", "memory", "config", "backends", "modes", "cli", "cli_with_modes"):
        if hasattr(sb_pkg, submodule_name):
            continue
        full_name = f"session_buddy.{submodule_name}"
        submodule = sys.modules.get(full_name)
        if submodule is None or getattr(submodule, "__file__", None) is None:
            try:
                __import__(full_name)
            except Exception:
                continue
            submodule = sys.modules.get(full_name)
            if submodule is None or getattr(submodule, "__file__", None) is None:
                continue
        setattr(sb_pkg, submodule_name, submodule)


# Submodules of ``session_buddy.memory`` that string-form
# ``monkeypatch.setattr("session_buddy.memory.X.Y", ...)`` calls in tests
# like ``test_advanced_tools_coverage.py`` depend on. The
# ``session_buddy.memory`` package's ``__init__.py`` only eagerly imports
# ``category_evolution``; ``persistence``, ``schema_v2``, etc. are only
# loaded on demand. After the autouse
# ``restore_session_buddy_modules`` fixture re-imports ``session_buddy``,
# the freshly imported ``session_buddy.memory`` package has no
# ``persistence`` attribute, and string-form ``monkeypatch.setattr`` calls
# fail with ``AttributeError: module 'session_buddy.memory' has no
# attribute 'persistence'``.


_MEMORY_LAZY_SUBMODULES: tuple[str, ...] = (
    "persistence",
    "entity_extractor",
    "schema_v2",
    "migration",
)


def _re_attach_memory_submodules() -> None:
    """Re-attach lazily-imported ``session_buddy.memory`` submodules.

    Same pattern as ``_re_attach_git_worktrees_submodule`` but for
    ``session_buddy.memory``: the conftest's autouse
    ``restore_session_buddy_modules`` fixture can leave the
    ``session_buddy.memory`` package in a state where some of its
    submodules are in ``sys.modules`` but not set as attributes on the
    parent package. Without re-attaching them, string-form
    ``monkeypatch.setattr("session_buddy.memory.X.Y", ...)`` calls fail
    with ``AttributeError: module 'session_buddy.memory' has no
    attribute 'X'`` when run after tests like ``test_logging.py`` that
    install a stub ``session_buddy`` at module load time.
    """
    import sys  # noqa: PLC0415

    memory_pkg = sys.modules.get("session_buddy.memory")
    if memory_pkg is None or getattr(memory_pkg, "__file__", None) is None:
        return

    for submodule_name in _MEMORY_LAZY_SUBMODULES:
        if hasattr(memory_pkg, submodule_name):
            continue
        full_name = f"session_buddy.memory.{submodule_name}"
        submodule = sys.modules.get(full_name)
        if submodule is None or getattr(submodule, "__file__", None) is None:
            try:
                __import__(full_name)
            except Exception:
                continue
            submodule = sys.modules.get(full_name)
            if submodule is None or getattr(submodule, "__file__", None) is None:
                continue
        setattr(memory_pkg, submodule_name, submodule)
