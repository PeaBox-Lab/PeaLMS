"""SCIM 2.0 user provisioning subset (v0.9.0).

Implements the core user resource over the LMS employee directory:
list (with a small filter grammar), get, create, replace (PUT), patch
(JSON Patch subset) and delete (deprovision -> suspend). Responses use
the standard SCIM schemas and error shape. This is a provisioning
interface for IdP/HRIS connectors, not a full RFC 7644 server: Groups and
ServiceProviderConfig discovery are intentionally out of scope.
"""

from __future__ import annotations

import json
import re
import sqlite3

from . import services
from .audit import record
from .db import connection, row

USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
LIST_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:ListResponse"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ERROR_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Error"

_FILTER_TERM = re.compile(r"^(\w+)\s+(eq|ne|co|sw|ew|pr)\s+(.+)$", re.IGNORECASE)


class ScimError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def error_payload(status: int, detail: str) -> dict:
    return {"schemas": [ERROR_SCHEMA], "detail": detail, "status": str(status)}


# ---------------------------------------------------------------------------
# Representation mapping
# ---------------------------------------------------------------------------

def to_scim(employee: dict) -> dict:
    resource = {
        "schemas": [USER_SCHEMA],
        "id": employee["employee_id"],
        "externalId": employee["employee_id"],
        "userName": employee.get("user_name", ""),
        "name": {
            "formatted": employee.get("display_name", ""),
            "givenName": employee.get("first_name", ""),
            "familyName": employee.get("last_name", ""),
        },
        "displayName": employee.get("display_name", ""),
        "active": employee.get("employment_status") == "active",
        "meta": {"resourceType": "User"},
    }
    if employee.get("work_email"):
        resource["emails"] = [{"value": employee["work_email"],
                                "type": "work", "primary": True}]
    else:
        resource["emails"] = []
    for scim_key, field in (
            ("department", "department"), ("title", "job_title"),
            ("employeeNumber", "employee_id")):
        if employee.get(field):
            resource[scim_key] = employee[field]
    if employee.get("manager_employee_id"):
        manager = row("SELECT display_name FROM employees WHERE employee_id=?",
                      (employee["manager_employee_id"],))
        resource["manager"] = {
            "value": employee["manager_employee_id"],
            "display": manager["display_name"] if manager else
            employee["manager_employee_id"],
        }
    modified = employee.get("source_last_modified_at") or employee.get("hire_date")
    if modified:
        resource["meta"]["lastModified"] = modified
    if employee.get("hire_date"):
        resource["meta"]["created"] = employee["hire_date"]
    return resource


def _from_scim(body: dict, existing: dict | None = None) -> dict:
    """Map a SCIM user body onto LMS employee fields."""
    if not isinstance(body, dict):
        raise ScimError(400, "SCIM user must be a JSON object")
    existing = existing or {}
    name = body.get("name") or {}
    given = str(name.get("givenName") or existing.get("first_name") or "").strip()
    family = str(name.get("familyName") or existing.get("last_name") or "").strip()
    formatted = str(name.get("formatted") or body.get("displayName")
                    or existing.get("display_name") or "").strip()
    if not given and formatted:
        parts = formatted.split(None, 1)
        given = parts[0]
        family = family or (parts[1] if len(parts) > 1 else "")
    emails = body.get("emails") or []
    email = ""
    if isinstance(emails, list):
        primary = next((e for e in emails
                        if isinstance(e, dict) and e.get("primary")), None)
        chosen = primary or next((e for e in emails if isinstance(e, dict)), None)
        if chosen:
            email = str(chosen.get("value") or "").strip()
    manager = body.get("manager")
    if isinstance(manager, dict):
        manager_id = str(manager.get("value") or "").strip()
    else:
        manager_id = str(manager or "").strip()
    active = body.get("active", existing.get("employment_status") == "active")
    data = {
        "employee_id": str(body.get("externalId") or body.get("id")
                           or existing.get("employee_id") or "").strip(),
        "user_name": str(body.get("userName")
                         or existing.get("user_name") or "").strip(),
        "first_name": given,
        "last_name": family,
        "display_name": formatted or f"{given} {family}".strip(),
        "work_email": email or str(existing.get("work_email", "")),
        "employment_status": "active" if active else "inactive",
        "manager_employee_id": manager_id,
        "department": str(body.get("department")
                          or existing.get("department") or ""),
        "job_title": str(body.get("title") or body.get("jobTitle")
                         or existing.get("job_title") or ""),
    }
    # Lenient pass-through for LMS-native fields an IdP may also send.
    for field in services.EMPLOYEE_FIELDS:
        if field not in data and body.get(field) not in (None, ""):
            data[field] = str(body[field])
        elif field not in data:
            data[field] = str(existing.get(field, "") or "")
    if not data["employee_id"]:
        data["employee_id"] = data["user_name"]
    if not data["user_name"]:
        raise ScimError(400, "userName is required")
    if not data["first_name"] and not data["last_name"]:
        data["first_name"] = data["user_name"]
    return data


def _update_employee(employee_id: str, data: dict, actor: str) -> dict:
    fields = [f for f in services.EMPLOYEE_FIELDS if f != "employee_id"]
    with connection() as conn:
        conn.execute(
            "UPDATE employees SET " + ", ".join(f"{f}=?" for f in fields)
            + ", updated_at=CURRENT_TIMESTAMP WHERE employee_id=?",
            [str(data.get(f, "") or "") for f in fields] + [employee_id],
        )
        record("EmployeeUpdated", actor, "employee", employee_id,
               {"source": "scim"}, conn=conn)
    return services.get_employee(employee_id)


def _require(employee_id: str) -> dict:
    employee = services.get_employee(str(employee_id))
    if not employee:
        raise ScimError(404, f"User {employee_id} not found")
    return employee


# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------

def _parse_filter(expression: str) -> list[tuple[str, str, str]]:
    terms = []
    for chunk in re.split(r"\s+and\s+", str(expression or "").strip(),
                          flags=re.IGNORECASE):
        chunk = chunk.strip()
        if not chunk:
            continue
        match = _FILTER_TERM.match(chunk)
        if not match:
            raise ScimError(400, f"Unsupported filter: {expression!r}")
        attr, op, raw_value = match.group(1), match.group(2).lower(), match.group(3)
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            value = json.loads(value)
        terms.append((attr, op, str(value)))
    return terms


def _matches(employee: dict, terms: list[tuple[str, str, str]]) -> bool:
    def actual(attr: str) -> str:
        lowered = attr.lower()
        if lowered == "username":
            return str(employee.get("user_name", ""))
        if lowered == "externalid":
            return str(employee.get("employee_id", ""))
        if lowered == "department":
            return str(employee.get("department", ""))
        if lowered == "title":
            return str(employee.get("job_title", ""))
        if lowered == "givenname":
            return str(employee.get("first_name", ""))
        if lowered == "familyname":
            return str(employee.get("last_name", ""))
        if lowered == "active":
            return "true" if employee.get("employment_status") == "active" else "false"
        raise ScimError(400, f"Unsupported filter attribute: {attr}")

    for attr, op, value in terms:
        current = actual(attr)
        if op == "pr":
            if not current or current == "false":
                return False
        elif op == "eq" and current.lower() != value.lower():
            return False
        elif op == "ne" and current.lower() == value.lower():
            return False
        elif op == "co" and value.lower() not in current.lower():
            return False
        elif op == "sw" and not current.lower().startswith(value.lower()):
            return False
        elif op == "ew" and not current.lower().endswith(value.lower()):
            return False
    return True


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------

def list_users(*, filter_expr: str = "", start_index: int = 1,
               count: int = 100) -> dict:
    terms = _parse_filter(filter_expr)
    with connection() as conn:
        employees = [dict(item) for item in conn.execute(
            "SELECT * FROM employees ORDER BY employee_id").fetchall()]
    matched = [item for item in employees if _matches(item, terms)]
    start = max(1, int(start_index or 1))
    page_size = max(1, min(int(count or 100), 1000))
    page = matched[start - 1:start - 1 + page_size]
    return {
        "schemas": [LIST_SCHEMA],
        "totalResults": len(matched),
        "startIndex": start,
        "itemsPerPage": len(page),
        "Resources": [to_scim(item) for item in page],
    }


def get_user(employee_id: str) -> dict:
    return to_scim(_require(employee_id))


def create_user(body: dict, actor: str) -> dict:
    data = _from_scim(body)
    try:
        employee = services.create_employee(data, actor)
    except sqlite3.IntegrityError as exc:
        raise ScimError(409, "A user with this id or userName already exists") from exc
    except ValueError as exc:
        raise ScimError(400, str(exc)) from exc
    return to_scim(employee)


def replace_user(employee_id: str, body: dict, actor: str) -> dict:
    existing = _require(employee_id)
    data = _from_scim(body, existing)
    data["employee_id"] = str(employee_id)
    return to_scim(_update_employee(str(employee_id), data, actor))


def patch_user(employee_id: str, body: dict, actor: str) -> dict:
    existing = _require(employee_id)
    operations = body.get("Operations") if isinstance(body, dict) else None
    if not isinstance(operations, list):
        raise ScimError(400, "PatchOp body must carry an Operations list")
    data = {field: str(existing.get(field, "") or "")
            for field in services.EMPLOYEE_FIELDS}
    for operation in operations:
        if not isinstance(operation, dict):
            raise ScimError(400, "Each SCIM operation must be an object")
        op = str(operation.get("op", "")).lower()
        path = str(operation.get("path", "")).strip()
        value = operation.get("value")
        if op not in ("add", "replace", "remove"):
            raise ScimError(400, f"Unsupported patch op: {op!r}")
        apply_value = "" if op == "remove" else value
        lowered = path.lower()
        if lowered in ("id", "externalid"):
            continue  # identity is immutable in this mapping
        elif lowered == "active":
            if op != "remove":
                data["employment_status"] = "active" if apply_value else "inactive"
        elif lowered == "department":
            data["department"] = str(apply_value or "")
        elif lowered in ("title", "jobtitle"):
            data["job_title"] = str(apply_value or "")
        elif lowered == "username":
            data["user_name"] = str(apply_value or "")
        elif lowered == "displayname":
            data["display_name"] = str(apply_value or "")
        elif lowered == "name.givenname":
            data["first_name"] = str(apply_value or "")
        elif lowered == "name.familyname":
            data["last_name"] = str(apply_value or "")
        elif lowered == "name.formatted":
            data["display_name"] = str(apply_value or "")
        elif lowered.startswith("emails"):
            chosen = (apply_value or [])
            if isinstance(chosen, list) and chosen:
                first = chosen[0]
                data["work_email"] = str(first.get("value") or "") \
                    if isinstance(first, dict) else str(first)
            elif op == "remove":
                data["work_email"] = ""
        elif lowered == "manager.value":
            data["manager_employee_id"] = str(apply_value or "")
        elif lowered in services.EMPLOYEE_FIELDS:
            data[lowered] = str(apply_value or "")
        else:
            raise ScimError(400, f"Unsupported patch path: {path!r}")
    return to_scim(_update_employee(str(employee_id), data, actor))


def delete_user(employee_id: str, actor: str) -> None:
    _require(employee_id)
    with connection() as conn:
        conn.execute(
            "UPDATE employees SET employment_status='inactive', "
            "updated_at=CURRENT_TIMESTAMP WHERE employee_id=?",
            (str(employee_id),),
        )
        conn.execute(
            "DELETE FROM employee_roles WHERE employee_id=? AND role!='learner'",
            (str(employee_id),),
        )
        record("EmployeeDeprovisioned", actor, "employee", str(employee_id),
               {"source": "scim"}, conn=conn)


__all__ = [
    "ERROR_SCHEMA", "ScimError", "create_user", "delete_user", "error_payload",
    "get_user", "list_users", "patch_user", "replace_user",
]
