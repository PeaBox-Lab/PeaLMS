"""Service-account API keys (v0.8.0).

Integrations (HRIS sync, reporting pipelines, LRS bridges) authenticate with
the ``X-API-Key`` header instead of a user session. Keys are high-entropy
tokens; only their SHA-256 hash is stored, the plaintext is shown exactly
once at creation/rotation. Each key carries one application role — the same
permission catalogue as human sessions — and can be expired or revoked.
Keys are ignored in pure ``proxy`` auth mode, where the identity provider
assertion is the only accepted credential.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from .audit import record
from .db import connection, row
from .permissions import ROLE_PERMISSIONS

_SLUG = re.compile(r"[^a-z0-9]+")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _clean_name(name) -> str:
    cleaned = str(name or "").strip()
    if not cleaned or len(cleaned) > 80:
        raise ValueError("name is required and must be at most 80 characters")
    return cleaned


def _actor_for(name: str) -> str:
    slug = _SLUG.sub("-", name.lower()).strip("-") or "service"
    return f"svc:{slug}"


def _expiry(data: dict) -> str | None:
    days = data.get("expires_days")
    if days in (None, ""):
        return None
    try:
        days = int(days)
    except (TypeError, ValueError) as exc:
        raise ValueError("expires_days must be an integer") from exc
    if not 1 <= days <= 3650:
        raise ValueError("expires_days must be between 1 and 3650")
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _public(item: dict) -> dict:
    item = dict(item)
    item.pop("key_hash", None)
    return item


def create_key(data: dict, actor: str = "admin") -> dict:
    name = _clean_name(data.get("name"))
    role = str(data.get("role", "learner")).strip()
    if role not in ROLE_PERMISSIONS:
        raise ValueError(f"role must be one of: {', '.join(sorted(ROLE_PERMISSIONS))}")
    service_actor = str(data.get("actor", "")).strip() or _actor_for(name)
    if len(service_actor) > 128:
        raise ValueError("actor must be at most 128 characters")
    token = secrets.token_urlsafe(32)
    expires_at = _expiry(data)
    with connection() as conn:
        cur = conn.execute(
            "INSERT INTO api_keys(name,actor,role,key_prefix,key_hash,created_by,expires_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (name, service_actor, role, token[:10], _hash(token), actor, expires_at),
        )
        key_id = int(cur.lastrowid)
        record("ApiKeyCreated", actor, "api_key", key_id,
               {"name": name, "role": role, "actor": service_actor,
                "expires_at": expires_at}, conn=conn)
    return {"id": key_id, "name": name, "actor": service_actor, "role": role,
            "key_prefix": token[:10], "expires_at": expires_at,
            "api_key": token}


def list_keys() -> list[dict]:
    with connection() as conn:
        found = [dict(item) for item in conn.execute(
            "SELECT id,name,actor,role,key_prefix,created_by,created_at,"
            "expires_at,revoked_at,last_used_at,use_count FROM api_keys "
            "ORDER BY id DESC"
        ).fetchall()]
    return found


def verify_key(token: str) -> dict | None:
    """Resolve an ``X-API-Key`` token to an identity, or ``None``."""
    token = str(token or "").strip()
    if not token:
        return None
    found = row(
        "SELECT * FROM api_keys WHERE key_hash=?", (_hash(token),)
    )
    if not found:
        return None
    # Constant-time compare is inherent in the hash lookup; explicit check
    # here keeps the invariant obvious if storage ever changes.
    if not hmac.compare_digest(found["key_hash"], _hash(token)):
        return None
    if found.get("revoked_at"):
        return None
    if found.get("expires_at") and str(found["expires_at"]) <= _now():
        return None
    with connection() as conn:
        conn.execute(
            "UPDATE api_keys SET last_used_at=?, use_count=use_count+1 WHERE id=?",
            (_now(), found["id"]),
        )
    return {"actor": found["actor"], "role": found["role"],
            "source": "api_key", "key_id": int(found["id"])}


def revoke_key(key_id: int, actor: str = "admin") -> dict:
    with connection() as conn:
        found = conn.execute("SELECT * FROM api_keys WHERE id=?",
                             (int(key_id),)).fetchone()
        if not found:
            raise ValueError("API key not found")
        if not found["revoked_at"]:
            conn.execute(
                "UPDATE api_keys SET revoked_at=? WHERE id=?",
                (_now(), int(key_id)))
        record("ApiKeyRevoked", actor, "api_key", int(key_id),
               {"name": found["name"]}, conn=conn)
    return _public(dict(found)) | {"revoked_at": _now()}


def rotate_key(key_id: int, actor: str = "admin") -> dict:
    """Issue a replacement token; the previous token stops working at once."""
    token = secrets.token_urlsafe(32)
    with connection() as conn:
        found = conn.execute("SELECT * FROM api_keys WHERE id=?",
                             (int(key_id),)).fetchone()
        if not found:
            raise ValueError("API key not found")
        if found["revoked_at"]:
            raise ValueError("A revoked API key cannot be rotated; create a new key")
        conn.execute(
            "UPDATE api_keys SET key_hash=?, key_prefix=?, revoked_at=NULL "
            "WHERE id=?",
            (_hash(token), token[:10], int(key_id)),
        )
        record("ApiKeyRotated", actor, "api_key", int(key_id),
               {"name": found["name"]}, conn=conn)
    return {"id": int(key_id), "name": found["name"], "actor": found["actor"],
            "role": found["role"], "key_prefix": token[:10],
            "expires_at": found["expires_at"], "api_key": token}


__all__ = ["create_key", "list_keys", "revoke_key", "rotate_key", "verify_key"]
