"""Daily rebuild of the local structure index (``data/structure-index.jsonl``).

The index merges the public structure datasets (EVE Ref history, Adam4EVE, CCP Static Data Export); the scout reads
it for structures nobody here may read. Building it downloads the files that are not on disk yet (the first run is
about 700 MB, later runs a few MB) and merges everything, so it runs in a child process: the memory it needs is given
back when it ends and the event loop of the web server is never blocked. The job wakes up every few minutes and
starts a run when the list is older than ``structures.index_job_hours``; the age comes from the ``built_at`` of
``structure-index.meta.json``, so a restart of the container neither skips nor repeats a run.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import logging
import shutil
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

from .config import StructureScoutSettings

log = logging.getLogger("evedm.index_job")

META_NAME = "structure-index.meta.json"
CHECK_EVERY_S = 600.0  # how often the job looks at the age of the list
FIRST_CHECK_S = 90.0  # after start-up: let the web server settle first
MIN_FREE_MB = 500  # a run needs room for the downloads and the new list
TAIL_LINES = 25


def built_at(meta_file: Path) -> float | None:
    """Unix time the list was built (``built_at`` of the meta file), or None when there is none."""
    try:
        text = json.loads(meta_file.read_text(encoding="utf-8"))["built_at"]
        return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()  # noqa: UP017
    except (OSError, ValueError, KeyError, TypeError):
        return None


class StructureIndexJob:
    def __init__(
        self,
        settings: StructureScoutSettings,
        data_dir: Path,
        *,
        command: list[str] | None = None,
        check_every_s: float = CHECK_EVERY_S,
        first_check_s: float = FIRST_CHECK_S,
    ):
        self.s = settings
        self.data_dir = Path(data_dir)
        self.meta_file = self.data_dir / META_NAME
        self.command = command or [
            sys.executable,
            "-m",
            "evedm.structure_index_build",
            "all",
            "--data-dir",
            str(self.data_dir),
        ]
        self.check_every_s = check_every_s
        self.first_check_s = first_check_s
        self.state: dict[str, Any] = {
            "running": False,
            "runs": 0,
            "last_run_at": None,
            "last_status": None,  # ok | partial (some downloads failed, list still built) | failed | timeout | no_space
            "last_seconds": None,
            "last_error": None,
            "output_tail": [],
        }
        self._retry_at = 0.0
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    # -- when ---------------------------------------------------------------------------------------
    def age_s(self, now: float | None = None) -> float | None:
        built = built_at(self.meta_file)
        return None if built is None else (now if now is not None else time.time()) - built

    def due(self, now: float | None = None) -> bool:
        now = now if now is not None else time.time()
        if self.state["running"] or now < self._retry_at:
            return False
        age = self.age_s(now)
        return age is None or age >= self.s.index_job_hours * 3600

    def status(self) -> dict[str, Any]:
        built = built_at(self.meta_file)
        return {
            "enabled": self.s.index_job_enabled,
            "built_at": None if built is None else dt.datetime.fromtimestamp(built, dt.timezone.utc).isoformat(),  # noqa: UP017
            "age_hours": None if built is None else round((time.time() - built) / 3600, 1),
            "every_hours": self.s.index_job_hours,
            **{k: v for k, v in self.state.items() if k != "output_tail"},
        }

    # -- one run ------------------------------------------------------------------------------------
    async def run_once(self) -> str:
        """Run the build now; returns the status (also kept in ``state``)."""
        if self.state["running"]:
            return "running"
        self.state["running"] = True
        started = time.time()
        before = built_at(self.meta_file)
        status, error = "failed", None
        tail: deque[str] = deque(maxlen=TAIL_LINES)
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            free_mb = shutil.disk_usage(self.data_dir).free // (1024 * 1024)
            if free_mb < MIN_FREE_MB:
                status, error = "no_space", f"only {free_mb} MB free in {self.data_dir} (need {MIN_FREE_MB})"
            else:
                log.info("structure index: build started")
                self._proc = await asyncio.create_subprocess_exec(
                    *self.command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                try:
                    await asyncio.wait_for(self._collect(tail), timeout=self.s.index_job_timeout_min * 60)
                    code = await self._proc.wait()
                    after = built_at(self.meta_file)
                    rebuilt = after is not None and (before is None or after > before)
                    if code == 0:
                        status = "ok"
                    elif rebuilt:
                        status, error = "partial", f"exit code {code}: some downloads failed, the list was built"
                    else:
                        error = f"exit code {code}"
                except TimeoutError:
                    status, error = "timeout", f"stopped after {self.s.index_job_timeout_min:g} minutes"
                    await self._kill()
        except (OSError, ValueError) as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
        finally:
            self._proc = None
            self.state.update(
                running=False,
                runs=self.state["runs"] + 1,
                last_run_at=started,
                last_status=status,
                last_seconds=round(time.time() - started, 1),
                last_error=error,
                output_tail=list(tail),
            )
        if status in ("ok", "partial"):
            self._retry_at = 0.0
            log.info("structure index: build %s in %.0f s", status, time.time() - started)
        else:
            self._retry_at = time.time() + self.s.index_job_retry_min * 60
            log.warning("structure index: build %s (%s); retry in %g min", status, error, self.s.index_job_retry_min)
            for line in tail:
                log.warning("structure index | %s", line)
        return status

    async def _collect(self, tail: deque[str]) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        async for raw in self._proc.stdout:
            tail.append(raw.decode("utf-8", "replace").rstrip()[:300])

    async def _kill(self) -> None:
        proc = self._proc
        if proc is None or proc.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), timeout=10)

    # -- background ---------------------------------------------------------------------------------
    async def _loop(self) -> None:
        try:
            delay = self.first_check_s
            while not self._stop.is_set():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=delay)
                    break
                except TimeoutError:
                    pass
                delay = self.check_every_s
                if self.due():
                    try:
                        await self.run_once()
                    except Exception:  # a failed run must never stop the daily job
                        log.exception("structure index: job step failed")
        finally:
            self.state["running"] = False

    def start(self) -> None:
        if self._task is None and self.s.index_job_enabled:
            self._task = asyncio.ensure_future(self._loop())

    async def stop(self) -> None:
        self._stop.set()
        await self._kill()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
