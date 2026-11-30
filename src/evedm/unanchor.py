"""Unanchoring statistics (UC-13): how often structures are unanchored, per system, region, corporation or alliance.

Every ``StructureUnanchoring`` and ``StructureItemsMovedToSafety`` (asset safety) notification is compressed
into one small row of ``unanchor_stats`` (the event's time, system, structure ID / name / link and owner
corporation, nothing else). The row outlives the notification: the
hourly purge of ``character_notifications`` archives a notification here before it deletes it, so the statistics
reach back further than ``notifications.retention_days``.

One row per event: the copies of one notification that several characters received collapse into one, and a
notification that names no structure, no name and no corporation is still one row (kept under its system).
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from typing import Any

from .db import Database
from .notifications import _SYSTEM_KEYS, NotificationService, _f, _first, parse_body, structure_name_of, structure_of
from .universe import GateGraph

TYPE = "StructureUnanchoring"
SAFETY = "StructureItemsMovedToSafety"  # a structure that was unanchored or lost is also seen as its assets moving
TYPES = (TYPE, SAFETY)
KINDS = {"both": TYPES, "unanchoring": (TYPE,), "safety": (SAFETY,)}
PERIODS: dict[str, int | None] = {"1m": 30, "3m": 90, "1y": 365, "all": None}
_CORP_KEYS = ("corpID", "corpId", "corporationID", "ownerCorpID")
_HREF = re.compile(r"""href=["']?(showinfo:[\d/]+)""")


def event_time(timestamp: str, fallback: float) -> float:
    """EVE time of a notification as epoch seconds; ``fallback`` (when it was stored) for an unreadable one."""
    try:
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return fallback


def corporation_of(body: dict[str, Any]) -> int | None:
    """The owner corporation: ``ownerCorpLinkData`` ([showinfo, 2, corpID]) or a plain ID key."""
    data = body.get("ownerCorpLinkData")
    if isinstance(data, (list, tuple)) and len(data) >= 3:
        return _first({"v": data[2]}, ("v",))
    return _first(body, _CORP_KEYS)


def link_of(body: dict[str, Any]) -> str | None:
    """The in-game link of the structure (``showinfo:<type>//<id>``) when the body carries one."""
    found = _HREF.search(str(body.get("structureLink") or ""))
    return found.group(1) if found else None


def entry_key(
    system_id: int | None, structure_id: int | None, name: str | None, corp_id: int | None, ntype: str = TYPE
) -> str:
    """What makes two notifications the same structure: its ID, else its name in the system, else the owner in the
    system, else just the system (a notification with no details at all)."""
    prefix = "" if ntype == TYPE else "safety:"  # the two types of one structure are separate entries
    if structure_id:
        return f"{prefix}s:{structure_id}"
    if name:
        return f"{prefix}n:{system_id or 0}:{name.casefold()}"
    if corp_id:
        return f"{prefix}c:{system_id or 0}:{corp_id}"
    return f"{prefix}x:{system_id or 0}"


def compress(row: Any, known_names: dict[int, str]) -> dict[str, Any]:
    """The few fields of one stored notification that the statistics keep."""
    body = parse_body(_f(row, "body") or "")
    structure_id = _f(row, "structure_id") or structure_of(row["type"], body)[0]
    system_id = _f(row, "solar_system_id") or _first(body, _SYSTEM_KEYS)
    name = known_names.get(structure_id) if structure_id else None
    name = name or structure_name_of(body)
    corp_id = corporation_of(body)
    return {
        "entry_key": entry_key(system_id, structure_id, name, corp_id, row["type"]),
        "notification_type": row["type"],
        "event_ts": event_time(row["timestamp"], _f(row, "created_at") or time.time()),
        "solar_system_id": system_id,
        "structure_id": structure_id,
        "structure_name": name,
        "structure_link": link_of(body),
        "corporation_id": corp_id,
    }


def archive(db: Database, rows: list[Any] | None = None) -> int:
    """Compress notifications into ``unanchor_stats`` (``rows``, or every stored one); returns the new entries.
    Safe to repeat: an entry that exists is left alone."""
    if rows is None:
        rows = db.query("SELECT * FROM character_notifications WHERE type IN (?,?)", TYPES)
    rows = [r for r in rows if r["type"] in TYPES]
    if not rows:
        return 0
    names = db.structure_names([r["structure_id"] for r in rows if _f(r, "structure_id")])
    keys = {id(r): NotificationService.event_key(r) for r in rows if r["type"] == SAFETY}
    checks = db.zkb_checks(list(keys.values())) if keys else {}
    entries = []
    for r in rows:
        entry = compress(r, names)
        check = checks.get(keys.get(id(r), ""))
        entry["kill_found"] = int(check is not None and check["status"] == "found")
        entries.append(entry)
    return db.save_unanchor_entries(entries)


def _scope_rows(
    rows: list[Any], graph: GateGraph, kind: str, value: int, alliance_corps: dict[int, set[int]]
) -> list[Any]:
    if kind == "system":
        return [r for r in rows if r["solar_system_id"] == value]
    if kind == "region":
        out = []
        for r in rows:
            idx = graph.index.get(r["solar_system_id"]) if r["solar_system_id"] else None
            if idx is not None and graph.region_of[idx] == value:
                out.append(r)
        return out
    if kind == "corporation":
        return [r for r in rows if r["corporation_id"] == value]
    corps = alliance_corps.get(value, set())
    return [r for r in rows if r["corporation_id"] in corps]


def grid_of(rows: list[Any]) -> list[list[int]]:
    """Notifications per weekday (Monday first) and hour of the day, both in EVE time (UTC)."""
    grid = [[0] * 24 for _ in range(7)]
    for r in rows:
        moment = datetime.fromtimestamp(r["event_ts"], UTC)
        grid[moment.weekday()][moment.hour] += 1
    return grid


def alliance_corps_of(db: Database) -> dict[int, set[int]]:
    rows = db.query("SELECT alliance_id, corps FROM alliance_corps")
    return {int(a): {int(c) for c in json.loads(corps)} for a, corps in rows}


def live_entries(db: Database, since: float | None) -> list[Any]:
    """The entries to count: those whose structure zKillboard did not show destroyed. An asset safety
    notification whose kill was found is a destruction, not an unanchoring."""
    return [r for r in db.unanchor_entries(since) if not r["kill_found"]]


def stats(
    db: Database,
    graph: GateGraph,
    period: str,
    scopes: dict[str, int],
    names: dict[int, str] | None = None,
    now: float | None = None,
    kind: str = "both",
) -> dict[str, Any]:
    """The weekday x hour grid of every given scope (``system``, ``region``, ``corporation``, ``alliance`` -> ID) over
    the period (``1m``, ``3m``, ``1y``, ``all``). A scope answers for itself; they are not combined."""
    days = PERIODS[period]
    now = time.time() if now is None else now
    rows = [
        r
        for r in live_entries(db, None if days is None else now - days * 86400)
        if r["notification_type"] in KINDS[kind]
    ]
    alliances = alliance_corps_of(db) if "alliance" in scopes else {}
    out = []
    for scope in ("system", "region", "corporation", "alliance"):
        if scope not in scopes:
            continue
        value = scopes[scope]
        chosen = _scope_rows(rows, graph, scope, value, alliances)
        grid = grid_of(chosen)
        if scope == "system":
            idx = graph.index.get(value)
            label = graph.names[idx] if idx is not None else str(value)
        elif scope == "region":
            label = graph.regions.get(value, str(value))
        else:
            label = (names or {}).get(value, f"{scope} {value}")
        out.append(
            {
                "kind": scope,
                "id": value,
                "name": label,
                "total": len(chosen),
                "structures": len({r["entry_key"] for r in chosen}),
                "max": max((max(line) for line in grid), default=0),
                "grid": grid,
                "known_corporations": len(alliances.get(value, ())) if scope == "alliance" else None,
            }
        )
    return {"period": period, "days": days, "types": kind, "scopes": out}


def facets(db: Database, graph: GateGraph, names: dict[int, str] | None = None) -> dict[str, list[dict[str, Any]]]:
    """What the four filters can be set to: the places and owners that have at least one stored entry."""
    rows = live_entries(db, None)
    systems: dict[int, int] = {}
    regions: dict[int, int] = {}
    corps: dict[int, int] = {}
    for r in rows:
        sid = r["solar_system_id"]
        if sid:
            systems[sid] = systems.get(sid, 0) + 1
            idx = graph.index.get(sid)
            if idx is not None:
                rid = graph.region_of[idx]
                regions[rid] = regions.get(rid, 0) + 1
        if r["corporation_id"]:
            corps[r["corporation_id"]] = corps.get(r["corporation_id"], 0) + 1
    alliances: dict[int, int] = {}
    for aid, members in alliance_corps_of(db).items():
        n = sum(count for corp, count in corps.items() if corp in members)
        if n:
            alliances[aid] = n
    names = names or {}

    def pack(counts: dict[int, int], label: Any) -> list[dict[str, Any]]:
        items = [{"id": i, "name": label(i), "count": n} for i, n in counts.items()]
        return sorted(items, key=lambda x: (-x["count"], x["name"].lower()))

    return {
        "systems": pack(systems, lambda i: graph.names[graph.index[i]] if i in graph.index else str(i)),
        "regions": pack(regions, lambda i: graph.regions.get(i, str(i))),
        "corporations": pack(corps, lambda i: names.get(i, f"corporation {i}")),
        "alliances": pack(alliances, lambda i: names.get(i, f"alliance {i}")),
    }
