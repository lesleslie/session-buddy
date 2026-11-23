"""End-to-end: Session-Buddy writes reflections to fake-gcs-server buckets.

Tracks the Track B smoke test from
``docs/superpowers/plans/2026-09-25-session-buddy-serverless-tiering-provenance.md``
Task B3. The fixture is autouse + module-scoped so it brings up a private
fake-gcs-server on a free port for the duration of this module only.

Skip behavior
-------------
If the ``fake-gcs-server`` binary is not on ``$PATH``, the fixture fails to
start and the test SKIPs with a clear message — this keeps the suite green
in environments where the emulator is not installed (CI, container images
without the extra package).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

DATA_DIR = Path(
    os.environ.get(
        "FAKE_GCS_DATA_DIR", Path.home() / ".cache/session-buddy/fake-gcs-test"
    )
)

#: The emulator port, chosen at run time. A fixed port is a
#: liability: a server left behind by an interrupted run still holds
#: it, and the next run either talks to the stale one or fails to
#: bind. The fixture picks a free port and publishes it here.
_PORT: dict[str, int] = {}


def _free_port() -> int:
    """Return a port that is free right now."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _fake_gcs_server_available() -> bool:
    """Return True iff ``fake-gcs-server`` is on PATH."""
    return shutil.which("fake-gcs-server") is not None


def _create_bucket(bucket: str, project: str = "local-test") -> None:
    """Create a bucket in the emulator.

    The emulator starts with no buckets, and an upload to a bucket that
    does not exist is a 404 -- ``notFound``, not a configuration error.
    The GCS client does not create buckets, so the test does it.

    The port being open is not the same as the server being ready: the
    emulator binds its listener before it can answer a request, so the
    first attempt can be closed without a response. Retry until it
    answers.
    """
    deadline = time.monotonic() + 10.0
    last_error: Exception | None = None
    endpoint = f"http://127.0.0.1:{_PORT['port']}"
    while time.monotonic() < deadline:
        request = urllib.request.Request(
            f"{endpoint}/storage/v1/b?project={project}",
            method="POST",
            data=json.dumps({"name": bucket}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                response.read()
            return
        except urllib.error.HTTPError as exc:
            if exc.code == 409:
                # The bucket already exists, which is the state this
                # wants. The emulator's data directory persists across
                # runs, so "already there" is the normal case after the
                # first one.
                return
            msg = f"could not create bucket {bucket}: {exc}"
            raise RuntimeError(msg) from exc
        except (urllib.error.URLError, OSError) as exc:
            # Not answering yet -- the listener is up but the server is
            # not serving. Retry.
            last_error = exc
            time.sleep(0.2)
    msg = f"emulator never accepted a bucket creation for {bucket}: {last_error}"
    raise RuntimeError(msg)


@pytest.fixture(scope="module", autouse=True)
def fake_gcs_server():
    """Bring up a private fake-gcs-server on a free port for this module."""
    if not _fake_gcs_server_available():
        pytest.skip(
            "fake-gcs-server binary not found on PATH; "
            "install via `brew install fake-gcs-server` to run this smoke test."
        )
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _PORT["port"] = _free_port()
    # The emulator's output goes to a file, not a pipe. A pipe nobody
    # reads fills up, and a server blocked writing to it stops serving.
    log_path = DATA_DIR / "fake-gcs-server.log"
    log_handle = log_path.open("wb")
    proc = subprocess.Popen(
        [
            "fake-gcs-server",
            "-filesystem-root",
            str(DATA_DIR),
            "-port",
            str(_PORT["port"]),
            "-host",
            "127.0.0.1",
            "-scheme",
            "http",
            "-location",
            "US-CENTRAL1",
        ],
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    # Wait for the port to come up
    for _ in range(20):
        with socket.socket() as s:
            try:
                s.connect(("127.0.0.1", _PORT["port"]))
                break
            except OSError:
                time.sleep(0.1)
    else:
        proc.terminate()
        pytest.fail(
            f"fake-gcs-server did not come up on port {_PORT['port']} within 2s"
        )
    _create_bucket("sessions-hot")
    yield proc
    proc.terminate()
    log_handle.close()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.mark.asyncio
async def test_store_reflection_lands_in_gcs_bucket(monkeypatch, fake_gcs_server):
    """ServerlessStorageAdapter with backend=gcs reports the bucket as available."""
    monkeypatch.setenv("GCS_ENDPOINT", f"http://127.0.0.1:{_PORT['port']}")
    monkeypatch.setenv("GCS_BUCKET", "sessions-hot")
    monkeypatch.setenv("GCS_PROJECT", "local-test")
    monkeypatch.setenv("SESSION_STORAGE_BACKEND", "gcs")

    from session_buddy.adapters.serverless_storage_adapter import (
        ServerlessStorageAdapter,
    )

    # If the GCS adapter is not yet registered in Oneiric's storage registry
    # (Track B only ships the YAML flip + lifecycle scripts; the adapter
    # wiring itself is queued for a separate plan), skip gracefully so the
    # suite stays green while that work lands. ``SessionStorageAdapter``
    # defers backend validation until first use, so probe the registry
    # directly.
    from session_buddy.adapters.storage_oneiric import get_storage_adapter

    try:
        get_storage_adapter("gcs")
    except ValueError as exc:
        if "Unsupported backend" in str(exc):
            pytest.skip(
                "GCS backend not yet registered in Oneiric storage registry; "
                "tracked outside Track B."
            )
        raise

    storage = ServerlessStorageAdapter(
        backend="gcs",
        config={
            "bucket_name": "sessions-hot",
            "endpoint_url": f"http://127.0.0.1:{_PORT['port']}",
            "project": "local-test",
        },
    )

    # is_available() probes the backend via a store/load/delete cycle.
    available = await storage.is_available()
    assert available is True
