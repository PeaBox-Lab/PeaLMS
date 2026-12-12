"""Append-only audit events with a SHA-256 hash chain (v0.6.0).

Each entry stores ``prev_hash`` (the previous entry's digest, or
``GENESIS_HASH`` for the first) and ``entry_hash`` over the canonical payload.
Any later edit, deletion or reordering of a stored row breaks verification.
``verify_chain`` recomputes the chain from genesis; rows written before v0.6.0
were backfilled by migration 7, and any row still missing a hash is reported as
``legacy_unverified`` rather than silently trusted.
"""

from __future__ import annotations

import hashlib
import json
import uuid

from .db import connection

GENESIS_HASH = "GENESIS"


def entry_digest(prev_hash: str, event_type, actor, entity_type, entity_id,
                 details_json: str, correlation_id: str) -> str:
    """Canonical digest for one audit entry (shared by writer and verifier)."""
    canonical = "|".join([
        str(prev_hash or GENESIS_HASH),
        str(event_type or ""),
        str(actor or ""),
        str(entity_type or ""),
        str(entity_id or ""),
        str(details_json or "{}"),
        str(correlation_id or ""),
    ])
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _head(conn) -> str:
    found = conn.execute(
        "SELECT entry_hash FROM audit_events WHERE entry_hash IS NOT NULL "
        "ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return found[0] if found else GENESIS_HASH


def record(event_type, actor, entity_type, entity_id, details=None,
           correlation_id=None, conn=None):
    cid = correlation_id or str(uuid.uuid4())
    payload = json.dumps(details or {}, sort_keys=True, default=str)
    sql = (
        "INSERT INTO audit_events(event_type,actor,entity_type,entity_id,"
        "details_json,correlation_id,prev_hash,entry_hash) "
        "VALUES(?,?,?,?,?,?,?,?)"
    )

    def insert(db):
        # Inside the caller's transaction (when conn is given) the head read
        # sees earlier uncommitted entries, which is exactly the chain order.
        # Take the write lock first so two writers cannot fork the chain by
        # reading the same head.
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        prev = _head(db)
        digest = entry_digest(prev, event_type, actor, entity_type,
                              entity_id, payload, cid)
        db.execute(sql, (event_type, actor, entity_type, str(entity_id),
                         payload, cid, prev, digest))
        return cid

    if conn is not None:
        return insert(conn)
    with connection() as db:
        return insert(db)


def verify_chain() -> dict:
    """Recompute the whole chain from genesis and report the first break."""
    with connection() as conn:
        rows = conn.execute(
            "SELECT id,event_type,actor,entity_type,entity_id,details_json,"
            "correlation_id,prev_hash,entry_hash FROM audit_events ORDER BY id"
        ).fetchall()
    prev = GENESIS_HASH
    legacy = 0
    for item in rows:
        if not item["entry_hash"]:
            legacy += 1
            continue
        if item["prev_hash"] != prev:
            return {"valid": False, "entries": len(rows),
                    "broken_at": int(item["id"]), "legacy_unverified": legacy,
                    "reason": "prev_hash does not link to the previous entry"}
        digest = entry_digest(
            item["prev_hash"], item["event_type"], item["actor"],
            item["entity_type"], item["entity_id"],
            item["details_json"] or "{}", item["correlation_id"] or "",
        )
        if digest != item["entry_hash"]:
            return {"valid": False, "entries": len(rows),
                    "broken_at": int(item["id"]), "legacy_unverified": legacy,
                    "reason": "entry_hash does not match the stored payload"}
        prev = item["entry_hash"]
    return {"valid": legacy == 0, "entries": len(rows), "broken_at": None,
            "legacy_unverified": legacy,
            "reason": "" if legacy == 0 else
            "hashed entries link correctly; unhashed legacy rows remain"}


def export_chain(limit: int = 1000, offset: int = 0) -> dict:
    """Return a page of audit entries with chain fields plus verification."""
    with connection() as conn:
        total = conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
        items = [dict(r) for r in conn.execute(
            "SELECT id,event_type,actor,entity_type,entity_id,details_json,"
            "correlation_id,prev_hash,entry_hash,created_at FROM audit_events "
            "ORDER BY id LIMIT ? OFFSET ?",
            (int(limit), int(offset)),
        ).fetchall()]
    return {"items": items, "total": int(total), "limit": int(limit),
            "offset": int(offset), "verification": verify_chain()}


__all__ = ["GENESIS_HASH", "entry_digest", "record", "verify_chain", "export_chain"]
