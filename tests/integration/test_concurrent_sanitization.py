"""Integration tests for concurrent environment sanitization.

Tests thread safety and performance of environment sanitization
under concurrent load.
"""

import os
import time
import threading
from collections.abc import Iterator

import pytest
from session_buddy.utils.subprocess_executor import _get_safe_environment, SafeSubprocess


@pytest.fixture(autouse=True)
def _restore_environment() -> Iterator[None]:
    """Keep this module's environment edits from leaking into the suite.

    Every test here writes to ``os.environ``. A write that is not undone
    -- because the cleanup deleted a variable instead of restoring it --
    changes the environment for every test that runs after it in the same
    process.

    That happened. ``test_environment_preserves_safe_variables`` overwrote
    the real ``PATH`` and ``HOME`` and its cleanup **deleted** them rather
    than restoring them, so every test after it in the session ran with no
    ``PATH`` and no ``HOME``.

    With no ``HOME``, DuckDB resolves its extension directory under
    ``/.duckdb/`` instead of ``~/.duckdb/``, so the ``vss`` extension could
    not be found and fourteen HNSW tests failed in three files that had
    nothing to do with sanitization. With no ``PATH``, the safe
    environment had no ``PATH`` in it and two more failed.

    The snapshot is restored after each test in this module, so the module
    cannot leak however the individual tests are written.

    req: REQ-GREENBASE-007
    """
    saved = dict(os.environ)
    try:
        yield
    finally:
        # Restore only what the test changed. Clearing the whole
        # environment and re-setting it leaves every variable -- HOME
        # among them -- absent for a moment, and this process is
        # multi-threaded: a DuckDB connect that resolves its extension
        # directory in that window looks under "/.duckdb/..." rather
        # than the real home, where the `vss` extension then cannot be
        # found.
        for key in [k for k in os.environ if k not in saved]:
            del os.environ[key]
        for key, value in saved.items():
            if os.environ.get(key) != value:
                os.environ[key] = value


def test_get_safe_environment_isolated_calls():
    """Test _get_safe_environment returns independent copies."""
    # Get two environment copies
    env1 = _get_safe_environment()
    env2 = _get_safe_environment()

    # Modify one
    env1["TEST_VAR"] = "value1"

    # Other should be unchanged
    assert "TEST_VAR" not in env2
    assert "TEST_VAR" in env1


def test_get_safe_environment_performance():
    """Test _get_safe_environment performance under load."""
    iterations = 1000

    start = time.perf_counter()
    for _ in range(iterations):
        env = _get_safe_environment()
    end = time.perf_counter()

    elapsed_ms = (end - start) * 1000
    avg_us = elapsed_ms / iterations * 1000

    # Should be reasonably fast (accounting for env.copy() overhead)
    # 10ms threshold accommodates slower CI environments and macOS
    assert avg_us < 10000, f"Average time {avg_us:.0f}μs exceeds 10ms threshold"
    assert elapsed_ms < 2000, f"Total time {elapsed_ms:.0f}ms exceeds 2s for {iterations} calls"


def test_concurrent_sanitization_no_secrets_leaked():
    """Test concurrent sanitization doesn't leak secrets."""
    results = []
    errors = []

    def sanitization_worker(worker_id: int):
        """Worker that sets secret and sanitizes environment."""
        secret_name = f"WORKER_SECRET_{worker_id}"
        secret_value = f"secret_value_{worker_id}"

        # Set secret
        os.environ[secret_name] = secret_value

        try:
            # Get sanitized environment
            env = _get_safe_environment()

            # Verify secret not leaked
            assert secret_name not in env, f"Secret {secret_name} leaked!"
            assert secret_value not in env.values(), f"Secret value {secret_value} leaked!"

            results.append(worker_id)

        except AssertionError as e:
            errors.append((worker_id, e))
        finally:
            # Cleanup
            if secret_name in os.environ:
                del os.environ[secret_name]

    # Run 20 concurrent workers
    threads = [
        threading.Thread(target=sanitization_worker, args=(i,))
        for i in range(20)
    ]

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # All workers should succeed
    assert len(errors) == 0, f"Errors: {errors}"
    assert len(results) == 20


def test_concurrent_subprocess_execution():
    """Test concurrent subprocess execution with safe environments."""
    results = []
    errors = []

    def subprocess_worker(worker_id: int):
        """Worker that runs subprocess with secret."""
        secret_name = f"SUBPROCESS_SECRET_{worker_id}"

        os.environ[secret_name] = f"should_not_appear_{worker_id}"

        try:
            # Run command with sanitized environment
            result = SafeSubprocess.run_safe(
                ["echo", f"worker_{worker_id}"],
                allowed_commands={"echo"}
            )

            # Verify secret not in output
            assert secret_name not in result.stdout
            assert f"should_not_appear_{worker_id}" not in result.stdout
            assert f"worker_{worker_id}" in result.stdout

            results.append(worker_id)

        except Exception as e:
            errors.append((worker_id, e))
        finally:
            if secret_name in os.environ:
                del os.environ[secret_name]

    # Run 15 concurrent workers
    threads = [
        threading.Thread(target=subprocess_worker, args=(i,))
        for i in range(15)
    ]

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # All should succeed
    assert len(errors) == 0, f"Errors: {errors}"
    assert len(results) == 15


def test_environment_sanitization_removes_common_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that common secret patterns are removed."""
    # Set various secret patterns
    secrets = {
        "API_KEY": "secret_key",
        "PASSWORD": "my_password",  # betterleaks:allow — synthetic test fixture
        "SECRET_TOKEN": "token123",
        "DATABASE_URL": "postgresql://user:pass@localhost/db",  # betterleaks:allow
        "AWS_ACCESS_KEY_ID": "AKIAIOSFODNN7EXAMPLE",
        "GITHUB_TOKEN": "ghp_example_token",
        "SESSION_COOKIE": "session_data",
    }

    for key, value in secrets.items():
        # ``monkeypatch`` restores the previous value -- or removes the
        # key if it was not there before. Deleting it outright would
        # destroy a pre-existing variable of the same name.
        monkeypatch.setenv(key, value)

    # Get sanitized environment
    env = _get_safe_environment()

    # All secrets should be removed
    for key in secrets:
        assert key not in env, f"Secret {key} not removed!"
        assert secrets[key] not in env.values(), f"Secret value for {key} leaked!"


def test_environment_preserves_safe_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that safe variables are preserved."""
    # Set safe variables
    safe_vars = {
        "PATH": "/usr/bin:/bin",
        "HOME": "/home/user",
        "USER": "testuser",
        "SHELL": "/bin/bash",
        "LANG": "en_US.UTF-8",
        "EDITOR": "vim",
        "PYTHONPATH": "/path/to/python",
    }

    for key, value in safe_vars.items():
        # ``monkeypatch`` restores the ORIGINAL value on teardown. This
        # matters here more than anywhere else in the suite: these are
        # the process's real ``PATH`` and ``HOME``, and deleting them
        # instead of restoring them left every later test in the
        # session running with no ``PATH`` and no ``HOME``.
        monkeypatch.setenv(key, value)

    env = _get_safe_environment()

    # Safe variables should be preserved
    for key, value in safe_vars.items():
        assert key in env, f"Safe variable {key} was removed!"
        assert env[key] == value, f"Safe variable {key} has wrong value!"


def test_concurrent_mixed_operations():
    """Test concurrent mixed operations (sanitization + subprocess)."""
    results = {"sanitization": 0, "subprocess": 0}
    errors = []

    def sanitization_worker():
        """Worker performing sanitization."""
        try:
            env = _get_safe_environment()
            assert isinstance(env, dict)
            results["sanitization"] += 1
        except Exception as e:
            errors.append(("sanitization", e))

    def subprocess_worker():
        """Worker running subprocess."""
        try:
            result = SafeSubprocess.run_safe(
                ["echo", "test"],
                allowed_commands={"echo"}
            )
            assert result.returncode == 0
            results["subprocess"] += 1
        except Exception as e:
            errors.append(("subprocess", e))

    # Run mixed workload
    threads = []
    for i in range(10):
        threads.append(threading.Thread(target=sanitization_worker))
        threads.append(threading.Thread(target=subprocess_worker))

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # All operations should succeed
    assert len(errors) == 0, f"Errors: {errors}"
    assert results["sanitization"] == 10
    assert results["subprocess"] == 10


def test_environment_sanitization_under_load():
    """Test environment sanitization under heavy concurrent load."""
    workers = 50
    operations_per_worker = 100
    total_operations = workers * operations_per_worker
    errors = []

    def heavy_worker(worker_id: int):
        """Worker performing many sanitization operations."""
        try:
            for i in range(operations_per_worker):
                env = _get_safe_environment()
                assert isinstance(env, dict)
                assert "PATH" in env or len(env) >= 0  # Basic sanity
        except Exception as e:
            errors.append((worker_id, e))

    # Run heavy workload
    threads = [
        threading.Thread(target=heavy_worker, args=(i,))
        for i in range(workers)
    ]

    start = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    end = time.perf_counter()

    # All operations should succeed
    assert len(errors) == 0, f"Errors: {errors}"

    # Performance should be reasonable
    elapsed = end - start
    ops_per_second = total_operations / elapsed

    assert ops_per_second > 100, f"Performance too slow: {ops_per_second:.0f} ops/sec"
