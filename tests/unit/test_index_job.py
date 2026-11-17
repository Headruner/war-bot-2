"""The daily structure index job: when it runs, what it records, and that a bad run never stops it."""

import asyncio
import datetime as dt
import json
import sys
import time

import pytest

from evedm.config import StructureScoutSettings
from evedm.index_job import META_NAME, StructureIndexJob, built_at


def write_meta(path, age_h):
    when = dt.datetime.now(dt.UTC) - dt.timedelta(hours=age_h)
    (path / META_NAME).write_text(json.dumps({"built_at": when.strftime("%Y-%m-%dT%H:%M:%SZ")}), encoding="utf-8")


def job(tmp_path, code, **settings):
    s = StructureScoutSettings(index_job_enabled=True, **settings)
    return StructureIndexJob(s, tmp_path, command=[sys.executable, "-c", code], check_every_s=0.05, first_check_s=0.01)


WRITE_META = (
    "import datetime as d, json, pathlib; "
    "pathlib.Path(r'{p}', '" + META_NAME + "').write_text(json.dumps("
    "{{'built_at': d.datetime.now(d.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}}))"
)


def test_it_is_due_when_the_list_is_missing_or_older_than_a_day(tmp_path):
    j = job(tmp_path, "pass")
    assert built_at(tmp_path / META_NAME) is None and j.due()  # no list yet: build one
    write_meta(tmp_path, 2)
    assert not j.due()
    write_meta(tmp_path, 25)
    assert j.due() and 24.9 < j.age_s() / 3600 < 25.1
    j.s.index_job_hours = 48
    assert not j.due()  # the interval is a setting


@pytest.mark.anyio
async def test_a_successful_run_is_recorded(tmp_path):
    j = job(tmp_path, WRITE_META.format(p=tmp_path) + "; print('merged 3 records')")
    assert await j.run_once() == "ok"
    st = j.status()
    assert st["last_status"] == "ok" and st["runs"] == 1 and st["last_error"] is None and not st["running"]
    assert st["age_hours"] is not None and st["age_hours"] < 0.1 and "merged 3 records" in j.state["output_tail"]
    assert not j.due()  # fresh now


@pytest.mark.anyio
async def test_a_failed_run_is_retried_later_not_at_once(tmp_path):
    j = job(tmp_path, "print('download failed'); raise SystemExit(2)", index_job_retry_min=30)
    assert await j.run_once() == "failed"
    assert j.state["last_status"] == "failed" and "exit code 2" in j.state["last_error"]
    assert "download failed" in j.state["output_tail"]
    assert not j.due()  # waits for the retry time
    assert j.due(time.time() + 31 * 60)  # then tries again


@pytest.mark.anyio
async def test_failed_downloads_that_still_built_the_list_are_partial(tmp_path):
    write_meta(tmp_path, 30)
    j = job(tmp_path, WRITE_META.format(p=tmp_path) + "; raise SystemExit(1)")
    assert await j.run_once() == "partial"
    assert not j.due()  # a built list is not retried before the next day


@pytest.mark.anyio
async def test_a_run_that_takes_too_long_is_stopped(tmp_path):
    j = job(tmp_path, "import time; time.sleep(60)", index_job_timeout_min=0.01)
    t0 = time.time()
    assert await j.run_once() == "timeout"
    assert time.time() - t0 < 20 and "stopped after" in j.state["last_error"] and not j.state["running"]


@pytest.mark.anyio
async def test_the_loop_runs_when_due_and_stops_cleanly(tmp_path):
    j = job(tmp_path, WRITE_META.format(p=tmp_path))
    j.start()
    for _ in range(100):
        if j.state["runs"]:
            break
        await asyncio.sleep(0.05)
    await j.stop()
    assert j.state["runs"] == 1 and j.state["last_status"] == "ok"  # built once, then not due again


def test_the_job_is_off_unless_switched_on(tmp_path):
    j = StructureIndexJob(StructureScoutSettings(), tmp_path)
    assert not j.status()["enabled"]
    j.start()
    assert j._task is None


@pytest.fixture
def anyio_backend():
    return "asyncio"
