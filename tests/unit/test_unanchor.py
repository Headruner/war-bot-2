"""Unanchoring statistics (NTF-40..NTF-44): compressed entries, rotation, scopes, periods and the API."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from common import JITA, PERIMETER
from evedm import unanchor
from evedm.config import Settings
from evedm.notifications import NotificationService
from evedm.wars.config import WarsSettings
from evedm.web.app import create_app

A, B = 2100000001, 2100000002
CORP = 98714515
BODY = (
    f"ownerCorpLinkData:\n- showinfo\n- 2\n- {CORP}\nownerCorpName: Mining and Research Collective\n"
    "solarsystemID: {system}\nstructureID: &id001 {sid}\nstructureShowInfoData:\n- showinfo\n- 35832\n- *id001\n"
    "structureTypeID: 35832\n"
)


def when(day: int, hour: int, month: int = 11) -> str:
    return f"2026-{month:02d}-{day:02d}T{hour:02d}:07:00Z"


def note(nid: int, ts: str, *, cid: int = A, system: int = JITA, sid: int | None = 1035000000001, body=None) -> dict:
    text = body if body is not None else BODY.format(system=system, sid=sid)
    return {
        "character_id": cid,
        "notification_id": nid,
        "type": "StructureUnanchoring",
        "timestamp": ts,
        "body": text,
        "solar_system_id": system,
        "structure_id": sid,
    }


def stored(db) -> list:  # noqa: ANN001
    return db.unanchor_entries(None)


def test_a_notification_is_compressed_to_the_few_fields(db):
    db.save_notifications([note(1, when(2, 17))])
    assert unanchor.archive(db) == 1
    (row,) = stored(db)
    assert row["entry_key"] == "s:1035000000001" and row["solar_system_id"] == JITA
    assert row["structure_id"] == 1035000000001 and row["corporation_id"] == CORP
    assert row["event_ts"] == datetime(2026, 11, 2, 17, 7, tzinfo=UTC).timestamp()
    assert set(row.keys()) == {
        "entry_key", "event_ts", "solar_system_id", "structure_id", "structure_name", "structure_link",
        "corporation_id", "notification_type", "kill_found",
    }  # fmt: skip
    assert row["notification_type"] == "StructureUnanchoring"


def test_the_copies_of_one_event_are_one_entry(db):
    db.save_notifications([note(1, when(2, 17), cid=A), note(9, when(2, 17), cid=B)])
    assert unanchor.archive(db) == 2 - 1
    assert unanchor.archive(db) == 0  # repeating changes nothing
    assert len(stored(db)) == 1


def test_an_entry_without_details_is_still_counted_once_per_event(db):
    db.save_notifications(
        [
            note(1, when(2, 17), sid=None, body=""),  # nothing but the system
            note(2, when(2, 17), cid=B, sid=None, body=""),  # the same event received by another character
            note(3, when(3, 9), sid=None, body="structureName: Old Keep\n"),  # a name that belongs to no ID
            note(4, when(4, 9), sid=None, body=f"ownerCorpLinkData: [showinfo, 2, {CORP}]\n"),
        ]
    )
    assert unanchor.archive(db) == 3
    keys = {r["entry_key"] for r in stored(db)}
    assert keys == {f"x:{JITA}", f"n:{JITA}:old keep", f"c:{JITA}:{CORP}"}


def test_the_purge_compresses_instead_of_deleting(db):
    db.save_notifications([note(1, when(2, 17))])
    db.execute("UPDATE character_notifications SET created_at=?", (time.time() - 90 * 86400,))
    assert db.purge_notifications(30) == 1
    assert db.notifications([A]) == []
    assert len(stored(db)) == 1  # the statistics keep it


def test_the_period_limits_the_counted_notifications(db, graph):
    now = datetime(2026, 11, 30, tzinfo=UTC).timestamp()
    db.save_notifications(
        [
            note(1, when(25, 10), sid=1),  # 5 days ago
            note(2, when(1, 10, month=9), sid=2),  # about 90 days ago
            note(3, when(1, 10, month=3), sid=3),  # 8 months ago
        ]
    )
    unanchor.archive(db)

    def total(period: str) -> int:
        return unanchor.stats(db, graph, period, {"system": JITA}, now=now)["scopes"][0]["total"]

    assert [total(p) for p in ("1m", "3m", "1y", "all")] == [1, 2, 3, 3]


def test_the_grid_counts_weekday_and_hour_in_eve_time(db, graph):
    db.save_notifications([note(1, when(2, 17), sid=1), note(2, when(2, 17), sid=2), note(3, when(3, 0), sid=3)])
    unanchor.archive(db)
    grid = unanchor.stats(db, graph, "all", {"system": JITA})["scopes"][0]["grid"]
    assert grid[0][17] == 2 and grid[1][0] == 1  # Monday 2026-11-02 and Tuesday
    assert sum(map(sum, grid)) == 3


def test_scopes_are_region_corporation_and_alliance_too(db, graph):
    db.save_notifications(
        [note(1, when(2, 17), sid=1), note(2, when(3, 5), system=PERIMETER, sid=2, cid=B)]  # both in The Forge
    )
    other = BODY.format(system=JITA, sid=3).replace(str(CORP), "98000001")
    db.save_notifications([note(3, when(4, 5), sid=3, body=other)])
    db.execute(
        "INSERT INTO alliance_corps(alliance_id, corps, updated_at) VALUES(?,?,?)", (99000001, json.dumps([CORP]), 0)
    )
    unanchor.archive(db)
    forge = graph.region_of[graph.index[JITA]]
    out = unanchor.stats(
        db, graph, "all", {"region": forge, "corporation": CORP, "alliance": 99000001, "system": PERIMETER}
    )
    by_kind = {s["kind"]: s for s in out["scopes"]}
    assert [s["kind"] for s in out["scopes"]] == ["system", "region", "corporation", "alliance"]
    assert by_kind["system"]["total"] == 1 and by_kind["region"]["total"] == 3
    assert by_kind["corporation"]["total"] == 2 and by_kind["alliance"]["total"] == 2
    assert by_kind["region"]["name"] == "The Forge" and by_kind["system"]["name"] == "Perimeter"
    facets = unanchor.facets(db, graph)
    assert {f["id"] for f in facets["alliances"]} == {99000001}
    assert [f["id"] for f in facets["systems"]][0] == JITA  # the busier system first


def web_settings(tmp_path) -> Settings:  # noqa: ANN001
    s = Settings()
    s.data_dir = tmp_path / "data"
    s.secret_key = "unanchor-secret"
    s.eve.client_id, s.eve.client_secret = "cid", "csecret"
    s.eve.sso_base = s.eve.esi_base = "http://127.0.0.1:9"
    s.web.auth = "none"
    s.access.alliance_ids = []
    s.alerts.enabled = False
    s.structures.enabled = False
    s.evescout.enabled = False
    s.notifications.min_structures = 0
    return s


def test_the_api_serves_facets_and_stats_and_the_notification_carries_its_scope(tmp_path):
    with TestClient(create_app(web_settings(tmp_path), WarsSettings(enabled=False))) as c:
        svc = c.app.state.svc
        svc.db.upsert_character(A, "Alpha One", "OK", ["esi-characters.read_notifications.v1"], owner_id=0)
        svc.db.save_notifications([note(1, when(2, 17))])
        unanchor.archive(svc.db)
        svc.db.execute(
            "INSERT INTO alliance_corps(alliance_id, corps, updated_at) VALUES(?,?,?)",
            (99000001, json.dumps([CORP]), 0),
        )

        stats = c.get(f"/api/unanchor/stats?period=all&system={JITA}&alliance=99000001").json()
        assert [s["kind"] for s in stats["scopes"]] == ["system", "alliance"]
        assert stats["scopes"][0]["total"] == 1 and stats["scopes"][0]["grid"][0][17] == 1
        assert c.get("/api/unanchor/stats?period=bogus").status_code == 400
        assert c.get("/api/unanchor/stats").json()["scopes"] == []
        assert c.get("/api/unanchor/facets").json()["systems"][0]["id"] == JITA

        item = c.get("/api/notifications?refresh=0&types=StructureUnanchoring").json()["items"][0]
        assert item["scope"] == {
            "system_id": JITA,
            "region_id": item["scope"]["region_id"],
            "corporation_id": CORP,
            "alliance_id": 99000001,
        }
        assert item["scope"]["region_id"]


def test_an_old_database_gets_the_statistics_table_in_place(tmp_path):
    from evedm.db import SCHEMA_VERSION, Database

    d = Database(tmp_path / "old.db", "wal")
    d.execute("DROP TABLE unanchor_stats")
    d.execute(  # the v22 shape: no notification type
        "CREATE TABLE unanchor_stats (entry_key TEXT NOT NULL, event_ts REAL NOT NULL, solar_system_id INTEGER, "
        "structure_id INTEGER, structure_name TEXT, structure_link TEXT, corporation_id INTEGER, "
        "PRIMARY KEY (entry_key, event_ts))"
    )
    d.execute("INSERT INTO unanchor_stats VALUES('s:1', 5, 1, 1, NULL, NULL, NULL)")
    d.execute("PRAGMA user_version=22")
    d.close()
    d = Database(tmp_path / "old.db", "wal")
    assert SCHEMA_VERSION == 24
    assert d.unanchor_entries(None)[0]["notification_type"] == "StructureUnanchoring"  # what v22 kept
    d.close()


@pytest.mark.parametrize("bad", ["", "not: [yaml", "- 1\n- 2\n"])
def test_a_broken_body_still_makes_an_entry_by_its_system(db, bad):
    db.save_notifications([note(1, when(2, 17), sid=None, body=bad)])
    assert unanchor.archive(db) == 1
    assert stored(db)[0]["entry_key"] == f"x:{JITA}"


SAFETY = (
    "assetSafetyDurationFull: 17280000000000\nisCorpOwned: false\nnewStationID: 60001039\nsolarsystemID: {system}\n"
    'structureID: &id001 {sid}\nstructureLink: <a href="showinfo:35833//{sid}">C6CG-W - Euphoria HQ</a>\n'
    "structureShowInfoData:\n- showinfo\n- 35833\n- *id001\nstructureTypeID: 35833\n"
)


def safety(nid: int, ts: str, *, sid: int = 1035000000001, cid: int = A) -> dict:
    return {
        **note(nid, ts, cid=cid, sid=sid, body=SAFETY.format(system=JITA, sid=sid)),
        "type": "StructureItemsMovedToSafety",
    }


def test_asset_safety_notifications_count_too_and_can_be_told_apart(db, graph):
    db.save_notifications([note(1, when(2, 17)), safety(2, when(2, 17)), safety(3, when(3, 5), sid=77)])
    assert unanchor.archive(db) == 3  # the same structure at the same minute: one entry per type
    keys = {r["entry_key"]: r for r in stored(db)}
    assert set(keys) == {"s:1035000000001", "safety:s:1035000000001", "safety:s:77"}
    assert keys["safety:s:77"]["structure_name"] == "C6CG-W - Euphoria HQ"
    assert keys["safety:s:77"]["corporation_id"] is None  # the body names no corporation

    def total(types: str) -> int:
        return unanchor.stats(db, graph, "all", {"system": JITA}, kind=types)["scopes"][0]["total"]

    assert [total(t) for t in ("both", "unanchoring", "safety")] == [3, 1, 2]


def test_the_purge_keeps_asset_safety_too(db):
    db.save_notifications([safety(1, when(2, 17))])
    db.execute("UPDATE character_notifications SET created_at=?", (time.time() - 90 * 86400,))
    db.purge_notifications(30)
    assert [r["notification_type"] for r in stored(db)] == ["StructureItemsMovedToSafety"]


def test_the_api_takes_the_notification_types(tmp_path):
    with TestClient(create_app(web_settings(tmp_path), WarsSettings(enabled=False))) as c:
        db = c.app.state.svc.db
        db.save_notifications([note(1, when(2, 17)), safety(2, when(3, 5), sid=77)])
        unanchor.archive(db)
        url = f"/api/unanchor/stats?period=all&system={JITA}"
        assert c.get(url).json()["scopes"][0]["total"] == 2
        assert c.get(url + "&types=safety").json()["scopes"][0]["total"] == 1
        assert c.get(url + "&types=unanchoring").json()["types"] == "unanchoring"
        assert c.get(url + "&types=bogus").status_code == 400


def zkb(db, row: dict, status: str) -> None:  # noqa: ANN001
    db.create_zkb_check(
        event_key=NotificationService.event_key(row),
        notification_type=row["type"],
        solar_system_id=row["solar_system_id"],
        received_at=time.time(),
        status=status,
    )


def test_asset_safety_with_a_kill_found_is_not_counted(db, graph):
    killed, quiet = safety(1, when(2, 17), sid=11), safety(2, when(3, 5), sid=22)
    db.save_notifications([note(3, when(4, 9), sid=33), killed, quiet])
    zkb(db, killed, "found")
    zkb(db, quiet, "not_found")
    unanchor.archive(db)
    out = unanchor.stats(db, graph, "all", {"system": JITA})["scopes"][0]
    assert out["total"] == 2 and out["structures"] == 2  # the unanchoring and the asset safety without a kill
    assert [f["count"] for f in unanchor.facets(db, graph)["systems"]] == [2]
    assert sum(r["kill_found"] for r in stored(db)) == 1  # kept, only not counted


def test_a_kill_found_after_the_entry_was_stored_removes_it(db, graph):
    pending = safety(1, when(2, 17), sid=11)
    db.save_notifications([pending])
    zkb(db, pending, "pending")
    unanchor.archive(db)
    assert unanchor.stats(db, graph, "all", {"system": JITA})["scopes"][0]["total"] == 1
    db.update_zkb_check(NotificationService.event_key(pending), status="found")
    assert unanchor.archive(db) == 0  # no new entry, the flag is set on the existing one
    assert unanchor.stats(db, graph, "all", {"system": JITA})["scopes"][0]["total"] == 0
