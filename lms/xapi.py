"""xAPI-lite statement store (v0.8.0).

A small Learning Record Store subset: statements are accepted in the common
xAPI shapes (actor/verb/object as objects or shorthand strings), normalized,
and stored idempotently by statement UUID. Internal learning events —
assignment completion and quiz attempts — emit statements automatically
inside their own transactions. This is deliberately not a full conformance
LRS (there is no attachments, multi-tenancy, or statement-forwarding);
it gives integrations a queryable, replayable record today.
"""

from __future__ import annotations

import json
import uuid

from .audit import record
from .db import connection


def _short_verb(verb: str) -> str:
    text = str(verb or "").strip()
    if "://" in text:
        tail = text.rstrip("/").rsplit("/", 1)[-1].rsplit("#", 1)[-1]
        return tail or text
    return text


def normalize(statement: dict) -> dict:
    """Normalize common xAPI shapes into storage fields."""
    if not isinstance(statement, dict):
        raise ValueError("statement must be an object")
    actor_raw = statement.get("actor")
    if isinstance(actor_raw, dict):
        account = actor_raw.get("account") or {}
        actor = str(account.get("name") or actor_raw.get("name")
                    or actor_raw.get("mbox") or "").strip()
    else:
        actor = str(actor_raw or "").strip()
    if not actor or len(actor) > 256:
        raise ValueError("statement actor is required")
    verb_raw = statement.get("verb")
    if isinstance(verb_raw, dict):
        verb = str(verb_raw.get("id") or "").strip()
    else:
        verb = str(verb_raw or "").strip()
    if not verb:
        raise ValueError("statement verb is required")
    object_raw = statement.get("object")
    if isinstance(object_raw, dict):
        object_id = str(object_raw.get("id") or "").strip()
        object_type = str(object_raw.get("objectType") or "Activity").strip()
    else:
        object_id = str(object_raw or "").strip()
        object_type = "Activity"
    if not object_id:
        raise ValueError("statement object is required")
    statement_id = str(statement.get("id") or "").strip() or str(uuid.uuid4())
    return {
        "statement_id": statement_id,
        "actor": actor,
        "verb": verb,
        "verb_short": _short_verb(verb),
        "object_id": object_id,
        "object_type": object_type,
        "result": statement.get("result") or {},
        "context": statement.get("context") or {},
    }


def _insert(conn, normalized: dict, stored_by: str) -> dict:
    existing = conn.execute(
        "SELECT statement_id FROM xapi_statements WHERE statement_id=?",
        (normalized["statement_id"],),
    ).fetchone()
    if existing:
        return {"statement_id": normalized["statement_id"],
                "deduplicated": True, "stored": False}
    conn.execute(
        "INSERT INTO xapi_statements(statement_id,actor,verb,verb_short,"
        "object_id,object_type,result_json,context_json,stored_by) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (normalized["statement_id"], normalized["actor"], normalized["verb"],
         normalized["verb_short"], normalized["object_id"],
         normalized["object_type"],
         json.dumps(normalized["result"], sort_keys=True, default=str)[:4000],
         json.dumps(normalized["context"], sort_keys=True, default=str)[:4000],
         stored_by),
    )
    record("XapiStatementStored", stored_by, "xapi_statement",
           normalized["statement_id"],
           {"actor": normalized["actor"], "verb": normalized["verb_short"],
            "object_id": normalized["object_id"]}, conn=conn)
    return {"statement_id": normalized["statement_id"],
            "deduplicated": False, "stored": True}


def record_statement(statement: dict, stored_by: str = "system",
                       conn=None) -> dict:
    normalized = normalize(statement)
    if conn is not None:
        return _insert(conn, normalized, stored_by)
    with connection() as db:
        return _insert(db, normalized, stored_by)


def record_many(statements: list, stored_by: str = "system") -> list[dict]:
    results = []
    for statement in statements if isinstance(statements, list) else []:
        try:
            results.append(record_statement(statement, stored_by))
        except (ValueError, TypeError) as exc:
            results.append({"statement_id": "", "deduplicated": False,
                            "stored": False, "error": str(exc)})
    return results


def emit(actor: str, verb_short: str, object_id: str, object_type: str = "",
         result: dict | None = None, stored_by: str = "system",
         conn=None) -> dict | None:
    """Best-effort internal emission; never breaks the calling transaction
    when ``conn`` is shared (callers may also ignore failures)."""
    verb = verb_short if "://" in str(verb_short) else \
        f"http://adlnet.gov/expapi/verbs/{verb_short}"
    statement = {
        "actor": actor, "verb": verb,
        "object": {"id": object_id, "objectType": object_type or "Activity"},
        "result": result or {},
    }
    try:
        return record_statement(statement, stored_by, conn=conn)
    except Exception:  # internal telemetry must not fail learning flows
        return None


def list_statements(*, actor: str = "", verb: str = "", object_id: str = "",
                    limit: int = 100, offset: int = 0) -> dict:
    clauses, params = [], []
    if actor:
        clauses.append("actor=?")
        params.append(str(actor))
    if verb:
        clauses.append("(verb_short=? OR verb=?)")
        params.extend([_short_verb(str(verb)), str(verb)])
    if object_id:
        clauses.append("object_id=?")
        params.append(str(object_id))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connection() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM xapi_statements{where}", params
        ).fetchone()[0]
        items = []
        for item in conn.execute(
            f"SELECT * FROM xapi_statements{where} ORDER BY id DESC "
            "LIMIT ? OFFSET ?",
            params + [int(limit), int(offset)],
        ).fetchall():
            row = dict(item)
            row["result"] = json.loads(row.pop("result_json") or "{}")
            row["context"] = json.loads(row.pop("context_json") or "{}")
            items.append(row)
    return {"items": items, "total": int(total),
            "limit": int(limit), "offset": int(offset)}


__all__ = ["emit", "list_statements", "normalize", "record_many",
           "record_statement"]
