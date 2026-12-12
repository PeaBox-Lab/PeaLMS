"""Idempotent offline-sync ledger (v0.7.0).

Offline clients queue learning events locally with a client-generated
``client_event_id`` and replay them when connectivity returns. Each event is
applied at most once: the ledger stores the result of the first application
and returns it (``deduplicated: true``) for every retry, so a dropped
response never double-records a quiz attempt or progress update. Events that
fail domain validation are *not* stored, so a corrected retry can succeed.
"""

from __future__ import annotations

import json
import sqlite3

from . import content
from .db import connection

EVENT_TYPES = ("lesson_progress", "quiz_attempt")
MAX_BATCH = 100


def _stored(client_event_id: str) -> dict | None:
    with connection() as conn:
        found = conn.execute(
            "SELECT employee_id,event_type,result_json FROM sync_events "
            "WHERE client_event_id=?", (client_event_id,),
        ).fetchone()
    if not found:
        return None
    return {
        "client_event_id": client_event_id,
        "event_type": found["event_type"],
        "employee_id": found["employee_id"],
        "deduplicated": True,
        "result": json.loads(found["result_json"] or "{}"),
    }


def _apply(employee_id: str, event: dict, actor: str) -> dict:
    event_type = str(event.get("type", "")).strip()
    privileged = actor != employee_id
    if event_type == "lesson_progress":
        outcome = content.record_lesson_progress(
            employee_id, int(event["lesson_id"]),
            position_seconds=event.get("position_seconds"),
            completed=bool(event.get("completed")),
            actor=actor, privileged=privileged,
        )
        assignment = outcome.get("assignment") or {}
        return {
            "lesson_id": outcome["lesson_id"],
            "assignment_status": assignment.get("status"),
        }
    if event_type == "quiz_attempt":
        outcome = content.submit_quiz(
            employee_id, int(event["lesson_id"]), event.get("answers", []),
            actor, privileged=privileged,
            client_attempt_id=str(event["client_event_id"]),
        )
        return {
            "lesson_id": outcome["lesson_id"], "score": outcome["score"],
            "passed": outcome["passed"], "attempts": outcome["attempts"],
            "deduplicated": bool(outcome.get("deduplicated")),
        }
    raise ValueError(f"Unknown sync event type: {event_type!r}")


def apply_event(employee_id: str, event: dict, actor: str | None = None) -> dict:
    """Apply one sync event idempotently; never raises for domain errors."""
    actor = actor or employee_id
    client_event_id = str(event.get("client_event_id", "")).strip()
    if not 8 <= len(client_event_id) <= 128:
        return {"client_event_id": client_event_id, "deduplicated": False,
                "error": "client_event_id must be 8-128 characters"}
    existing = _stored(client_event_id)
    if existing:
        if existing["employee_id"] != employee_id:
            return {"client_event_id": client_event_id, "deduplicated": False,
                    "error": "client_event_id already used by another employee"}
        return existing
    try:
        result = _apply(employee_id, event, actor)
    except (ValueError, KeyError, TypeError) as exc:
        return {"client_event_id": client_event_id, "deduplicated": False,
                "error": str(exc)}
    try:
        with connection() as conn:
            conn.execute(
                "INSERT INTO sync_events(employee_id,client_event_id,event_type,"
                "payload_json,result_json) VALUES(?,?,?,?,?)",
                (employee_id, client_event_id, str(event.get("type", "")),
                 json.dumps(event, sort_keys=True, default=str)[:4000],
                 json.dumps(result, sort_keys=True, default=str)[:4000]),
            )
    except sqlite3.IntegrityError:
        # Lost a race with a concurrent retry of the same event.
        raced = _stored(client_event_id)
        if raced:
            return raced
        raise
    return {
        "client_event_id": client_event_id,
        "event_type": str(event.get("type", "")),
        "employee_id": employee_id,
        "deduplicated": bool(result.get("deduplicated")),
        "result": result,
    }


def apply_batch(employee_id: str, events: list, actor: str | None = None) -> dict:
    if not isinstance(events, list) or not events:
        raise ValueError("events must be a non-empty list")
    if len(events) > MAX_BATCH:
        raise ValueError(f"A sync batch may contain at most {MAX_BATCH} events")
    results = []
    for event in events:
        if not isinstance(event, dict):
            results.append({"client_event_id": "", "deduplicated": False,
                            "error": "event must be an object"})
            continue
        results.append(apply_event(employee_id, event, actor))
    return {
        "employee_id": employee_id,
        "applied": sum(1 for item in results if "result" in item),
        "deduplicated": sum(1 for item in results if item.get("deduplicated")),
        "errors": sum(1 for item in results if "error" in item),
        "results": results,
    }


__all__ = ["EVENT_TYPES", "MAX_BATCH", "apply_batch", "apply_event"]
