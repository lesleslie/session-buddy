"""Lifespan-owned loop for Pax session transcript ingestion.

Pax writes one JSONL transcript per session under
``~/.config/pydantic-ai-pax/hooks/state/transcripts``. The ingester in
:mod:`session_buddy.ingesters.pax_transcript_ingester` parses those files
idempotently; this module runs it automatically while the MCP server is
alive so the corpus reaches ``conversations_v2`` without an operator
running the CLI by hand.

The loop tracks each transcript's ``(mtime_ns, size)`` and only opens the
reflection database when a file is new or changed. A missing transcript
directory is a normal no-op, not an error — Pax may not have written a
session yet.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from session_buddy.ingesters.pax_transcript_ingester import (
    DEFAULT_SOURCE_DIR,
    IngestStats,
    PaxTranscriptIngester,
)

if TYPE_CHECKING:
    from session_buddy.adapters.reflection_adapter_oneiric import (
        ReflectionDatabaseAdapterOneiric,
    )

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL_S = 60
FileSignature = tuple[int, int]
AdapterFactory = Callable[[], "ReflectionDatabaseAdapterOneiric"]


def _default_adapter_factory() -> ReflectionDatabaseAdapterOneiric:
    from session_buddy.adapters.reflection_adapter_oneiric import (
        ReflectionDatabaseAdapterOneiric,
    )
    from session_buddy.adapters.settings import ReflectionAdapterSettings

    return ReflectionDatabaseAdapterOneiric(
        settings=ReflectionAdapterSettings.from_settings()
    )


class PaxTranscriptIngestLoop:
    """Ingest new or changed Pax transcripts on a fixed interval."""

    def __init__(
        self,
        *,
        interval_s: int = DEFAULT_INTERVAL_S,
        source_dir: Path | str | None = None,
        project: str | None = None,
        include_sidechain: bool = False,
        adapter_factory: AdapterFactory | None = None,
    ) -> None:
        if interval_s < 0:
            msg = "interval_s must be >= 0"
            raise ValueError(msg)
        self.source_dir = (
            Path(source_dir).expanduser()
            if source_dir is not None
            else DEFAULT_SOURCE_DIR
        )
        self._interval_s = interval_s
        self._project = project
        self._include_sidechain = include_sidechain
        self._adapter_factory = adapter_factory or _default_adapter_factory
        self._seen: dict[Path, FileSignature] = {}
        self._task: asyncio.Task[None] | None = None
        self._stopped = asyncio.Event()

    async def start(self) -> None:
        if self._interval_s == 0:
            return
        if self._task is not None and not self._task.done():
            return
        self._stopped.clear()
        self._task = asyncio.create_task(self._run(), name="pax-transcript-ingest-loop")

    async def stop(self) -> None:
        self._stopped.set()
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001 - stop must not break lifespan exit
            logger.debug("pax_transcript_ingest_loop_stop_completed: %s", exc)
        self._task = None

    async def _run(self) -> None:
        while not self._stopped.is_set():
            try:
                stats = await self.run_once()
                if stats is not None and stats.turns_stored:
                    logger.info(
                        "pax_transcript_ingest_tick files=%d stored=%d",
                        stats.files_scanned,
                        stats.turns_stored,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one tick must not stop loop
                logger.warning("pax_transcript_ingest_tick_failed: %s", exc)
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopped.wait(), timeout=self._interval_s)

    def _changed_files(self) -> list[tuple[Path, FileSignature]]:
        try:
            paths = sorted(self.source_dir.glob("*.jsonl"))
        except OSError as exc:
            logger.warning(
                "pax_transcript_source_unreadable path=%s error=%s",
                self.source_dir,
                exc,
            )
            return []
        changed: list[tuple[Path, FileSignature]] = []
        unchanged: dict[Path, FileSignature] = {}
        for path in paths:
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
            except OSError as exc:
                logger.warning("pax_transcript_stat_failed path=%s error=%s", path, exc)
                continue
            signature = (stat.st_mtime_ns, stat.st_size)
            if self._seen.get(path) != signature:
                changed.append((path, signature))
            else:
                unchanged[path] = signature
        self._seen = unchanged
        return changed

    async def _ingest_one(
        self,
        ingester: PaxTranscriptIngester,
        path: Path,
        signature: FileSignature,
        stats: IngestStats,
    ) -> None:
        try:
            file_stats = await ingester.ingest_file(path)
        except OSError as exc:
            logger.warning("pax_transcript_ingest_failed path=%s error=%s", path, exc)
            stats.files_scanned += 1
            stats.files_failed += 1
            return
        stats.merge(file_stats)
        self._seen[path] = signature

    async def run_once(self) -> IngestStats | None:
        if not self.source_dir.exists():
            logger.debug("pax_transcript_source_missing path=%s", self.source_dir)
            return None
        if not self.source_dir.is_dir():
            logger.warning(
                "pax_transcript_source_not_directory path=%s", self.source_dir
            )
            return None
        changed = self._changed_files()
        if not changed:
            return IngestStats()
        adapter = self._adapter_factory()
        try:
            await adapter.initialize()
            ingester = PaxTranscriptIngester(
                adapter,
                source_dir=self.source_dir,
                project=self._project,
                include_sidechain=self._include_sidechain,
            )
            stats = IngestStats()
            for path, signature in changed:
                await self._ingest_one(ingester, path, signature, stats)
            return stats
        finally:
            await adapter.aclose()


async def start_pax_transcript_loop(
    settings: Any,
) -> PaxTranscriptIngestLoop | None:
    """Start the loop when enabled; return ``None`` when disabled."""
    session = getattr(settings, "session", None)
    if not getattr(session, "pax_transcript_ingest_enabled", True):
        return None
    interval = getattr(session, "pax_transcript_ingest_interval_s", DEFAULT_INTERVAL_S)
    if interval <= 0:
        return None
    source_dir = getattr(session, "pax_transcript_ingest_source_dir", None)
    project = getattr(session, "pax_transcript_ingest_project", None)
    loop = PaxTranscriptIngestLoop(
        interval_s=interval,
        source_dir=source_dir or None,
        project=project,
    )
    await loop.start()
    logger.info(
        "pax_transcript_ingest_loop_started interval_s=%d source_dir=%s",
        interval,
        loop.source_dir,
    )
    return loop
