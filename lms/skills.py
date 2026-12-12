"""Skills taxonomy, proficiency evidence, gap analysis and mastery reviews.

Skills are *derived from learning evidence*, not self-reported: completing a
course mapped to a skill raises the employee's level to that course's target
(never lowering a higher assessed level). Manual assessments by instructors or
learning admins record their provenance. Gap analysis compares the highest
target among an employee's assigned courses with their current level and
recommends published courses that close the gap. There is deliberately no
productivity scoring: every number here traces to a course, an assessment or
a quiz schedule the employee can inspect.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .audit import record
from .db import connection, row, rows

LEVEL_NAMES = {0: "None", 1: "Foundation", 2: "Working",
               3: "Proficient", 4: "Advanced", 5: "Expert"}
SKILL_SOURCES = ("course_completion", "assessment", "manual")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _code(value) -> str:
    return str(value or "").strip().upper()


def _level(value, *, allow_zero: bool = False) -> int:
    try:
        level = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("level must be an integer between 0 and 5") from exc
    low = 0 if allow_zero else 1
    if not low <= level <= 5:
        raise ValueError(f"level must be between {low} and 5")
    return level


def _skill_ref(conn, data: dict) -> dict:
    """Resolve a skill by ``skill_id`` or ``skill_code`` within a connection."""
    skill_id = data.get("skill_id")
    if skill_id in (None, ""):
        skill_id = data.get("skill")
    if skill_id not in (None, ""):
        found = conn.execute("SELECT * FROM skills WHERE id=?",
                            (int(skill_id),)).fetchone()
        if found:
            return dict(found)
        raise ValueError("Unknown skill")
    code = _code(data.get("skill_code"))
    if not code:
        raise ValueError("skill_id or skill_code is required")
    found = conn.execute("SELECT * FROM skills WHERE code=?", (code,)).fetchone()
    if not found:
        raise ValueError("Unknown skill")
    return dict(found)


def _decorate_skill(conn, item) -> dict:
    skill = dict(item)
    skill["active"] = bool(skill["active"])
    skill["course_count"] = int(conn.execute(
        "SELECT COUNT(*) FROM course_skills WHERE skill_id=?", (skill["id"],)
    ).fetchone()[0])
    skill["learner_count"] = int(conn.execute(
        "SELECT COUNT(*) FROM employee_skills WHERE skill_id=? AND level>0",
        (skill["id"],),
    ).fetchone()[0])
    return skill


# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------

def list_skills(q=None, *, active_only=False, category=None) -> list[dict]:
    clauses, params = [], []
    if active_only:
        clauses.append("active=1")
    if category:
        clauses.append("category=?")
        params.append(str(category))
    if q:
        like = f"%{q}%"
        clauses.append("(code LIKE ? OR name LIKE ? OR description LIKE ?)")
        params.extend([like] * 3)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with connection() as conn:
        found = conn.execute(
            f"SELECT * FROM skills{where} ORDER BY category, name", params
        ).fetchall()
        return [_decorate_skill(conn, item) for item in found]


def get_skill(skill_id) -> dict | None:
    with connection() as conn:
        found = conn.execute("SELECT * FROM skills WHERE id=?",
                            (int(skill_id),)).fetchone()
        return _decorate_skill(conn, found) if found else None


def create_skill(data, actor="admin") -> dict:
    code = _code(data.get("code"))
    name = str(data.get("name", "")).strip()
    if not code or not name:
        raise ValueError("code and name are required")
    with connection() as conn:
        cur = conn.execute(
            "INSERT INTO skills(code,name,description,category,active) "
            "VALUES(?,?,?,?,?)",
            (code, name, str(data.get("description", "")),
             str(data.get("category", "")).strip(),
             1 if data.get("active", True) else 0),
        )
        skill_id = int(cur.lastrowid)
        record("SkillCreated", actor, "skill", skill_id,
               {"code": code, "name": name}, conn=conn)
    return get_skill(skill_id)


def update_skill(skill_id, data, actor="admin") -> dict:
    updates = {}
    if "name" in data:
        updates["name"] = str(data["name"]).strip()
        if not updates["name"]:
            raise ValueError("name cannot be empty")
    if "code" in data:
        updates["code"] = _code(data["code"])
        if not updates["code"]:
            raise ValueError("code cannot be empty")
    for key in ("description", "category"):
        if key in data:
            updates[key] = str(data[key])
    if "active" in data:
        updates["active"] = 1 if data["active"] else 0
    if not updates:
        raise ValueError("No supported fields were supplied")
    updates["updated_at"] = _now()
    with connection() as conn:
        if not conn.execute("SELECT 1 FROM skills WHERE id=?",
                            (int(skill_id),)).fetchone():
            raise ValueError("Skill not found")
        conn.execute(
            f"UPDATE skills SET {', '.join(f'{k}=?' for k in updates)} WHERE id=?",
            list(updates.values()) + [int(skill_id)],
        )
        record("SkillUpdated", actor, "skill", int(skill_id),
               {"fields": sorted(updates)}, conn=conn)
    return get_skill(skill_id)


def delete_skill(skill_id, actor="admin") -> dict:
    with connection() as conn:
        if not conn.execute("SELECT 1 FROM skills WHERE id=?",
                            (int(skill_id),)).fetchone():
            raise ValueError("Skill not found")
        conn.execute("DELETE FROM skills WHERE id=?", (int(skill_id),))
        record("SkillDeleted", actor, "skill", int(skill_id), {}, conn=conn)
    return {"deleted": True, "id": int(skill_id)}


# ---------------------------------------------------------------------------
# Course -> skill mapping
# ---------------------------------------------------------------------------

def map_course_skill(course_code, data, actor="admin") -> dict:
    course_code = _code(course_code)
    target = _level(data.get("target_level", 1))
    try:
        weight = float(data.get("weight", 1) or 1)
    except (TypeError, ValueError) as exc:
        raise ValueError("weight must be a number") from exc
    if not 0 < weight <= 100:
        raise ValueError("weight must be between 0 and 100")
    with connection() as conn:
        if not conn.execute("SELECT 1 FROM courses WHERE course_code=?",
                            (course_code,)).fetchone():
            raise ValueError("Unknown course")
        skill = _skill_ref(conn, data)
        conn.execute(
            """
            INSERT INTO course_skills(course_code,skill_id,target_level,weight)
            VALUES(?,?,?,?)
            ON CONFLICT(course_code,skill_id)
            DO UPDATE SET target_level=excluded.target_level, weight=excluded.weight
            """,
            (course_code, skill["id"], target, weight),
        )
        record("CourseSkillMapped", actor, "course_skill",
               f"{course_code}:{skill['code']}",
               {"skill_id": skill["id"], "target_level": target}, conn=conn)
    return {"course_code": course_code, "skill_id": skill["id"],
            "skill_code": skill["code"], "target_level": target, "weight": weight}


def unmap_course_skill(course_code, skill_id, actor="admin") -> dict:
    with connection() as conn:
        conn.execute(
            "DELETE FROM course_skills WHERE course_code=? AND skill_id=?",
            (_code(course_code), int(skill_id)),
        )
        record("CourseSkillUnmapped", actor, "course_skill",
               f"{_code(course_code)}:{int(skill_id)}", {}, conn=conn)
    return {"deleted": True, "course_code": _code(course_code),
            "skill_id": int(skill_id)}


def course_skills(course_code) -> list[dict]:
    return rows(
        """
        SELECT cs.course_code, cs.skill_id, cs.target_level, cs.weight,
               s.code skill_code, s.name skill_name, s.category
        FROM course_skills cs JOIN skills s ON s.id=cs.skill_id
        WHERE cs.course_code=? ORDER BY s.name
        """,
        (_code(course_code),),
    )


# ---------------------------------------------------------------------------
# Employee proficiency
# ---------------------------------------------------------------------------

def _require_employee(conn, employee_id) -> dict:
    employee = conn.execute(
        "SELECT employee_id, display_name FROM employees WHERE employee_id=?",
        (str(employee_id),),
    ).fetchone()
    if not employee:
        raise ValueError("Unknown employee")
    return dict(employee)


def set_employee_skill(employee_id, data, actor="admin", *, source="assessment") -> dict:
    level = _level(data.get("level"), allow_zero=True)
    if source not in SKILL_SOURCES:
        raise ValueError("source must be one of: " + ", ".join(SKILL_SOURCES))
    with connection() as conn:
        employee = _require_employee(conn, employee_id)
        skill = _skill_ref(conn, data)
        evidence = str(data.get("evidence", "")).strip()
        conn.execute(
            """
            INSERT INTO employee_skills(employee_id,skill_id,level,source,evidence,assessed_by,updated_at)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(employee_id,skill_id) DO UPDATE SET
              level=excluded.level, source=excluded.source,
              evidence=excluded.evidence, assessed_by=excluded.assessed_by,
              updated_at=excluded.updated_at
            """,
            (employee["employee_id"], skill["id"], level, source, evidence,
             actor, _now()),
        )
        record("SkillLevelAssessed", actor, "employee_skill",
               f"{employee['employee_id']}:{skill['code']}",
               {"level": level, "source": source, "evidence": evidence}, conn=conn)
    return {"employee_id": employee["employee_id"], "skill_id": skill["id"],
            "skill_code": skill["code"], "level": level,
            "level_name": LEVEL_NAMES[level], "source": source, "evidence": evidence}


def award_for_completion(conn, employee_id, course_code, actor) -> list[dict]:
    """Raise proficiency from a completed course inside the caller's txn."""
    course_code = _code(course_code)
    awarded = []
    mappings = conn.execute(
        """
        SELECT cs.skill_id, cs.target_level, s.code skill_code
        FROM course_skills cs JOIN skills s ON s.id=cs.skill_id
        WHERE cs.course_code=? AND s.active=1
        """,
        (course_code,),
    ).fetchall()
    for mapping in mappings:
        current = conn.execute(
            "SELECT level FROM employee_skills WHERE employee_id=? AND skill_id=?",
            (employee_id, mapping["skill_id"]),
        ).fetchone()
        current_level = int(current["level"]) if current else 0
        target = int(mapping["target_level"])
        if target <= current_level:
            continue
        conn.execute(
            """
            INSERT INTO employee_skills(employee_id,skill_id,level,source,evidence,assessed_by,updated_at)
            VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(employee_id,skill_id) DO UPDATE SET
              level=excluded.level, source=excluded.source,
              evidence=excluded.evidence, assessed_by=excluded.assessed_by,
              updated_at=excluded.updated_at
            """,
            (employee_id, mapping["skill_id"], target, "course_completion",
             course_code, actor, _now()),
        )
        record("SkillLevelAwarded", actor, "employee_skill",
               f"{employee_id}:{mapping['skill_code']}",
               {"level": target, "course_code": course_code}, conn=conn)
        awarded.append({"skill_id": int(mapping["skill_id"]),
                        "skill_code": mapping["skill_code"], "level": target})
    return awarded


def employee_profile(employee_id) -> list[dict]:
    with connection() as conn:
        _require_employee(conn, employee_id)
        found = [dict(item) for item in conn.execute(
            """
            SELECT es.skill_id, es.level, es.source, es.evidence,
                   es.assessed_by, es.updated_at,
                   s.code skill_code, s.name skill_name, s.category
            FROM employee_skills es JOIN skills s ON s.id=es.skill_id
            WHERE es.employee_id=? ORDER BY s.name
            """,
            (str(employee_id),),
        ).fetchall()]
    for item in found:
        item["level_name"] = LEVEL_NAMES.get(int(item["level"]), "None")
    return found


# ---------------------------------------------------------------------------
# Gap analysis
# ---------------------------------------------------------------------------

def _targets_for(conn, employee_id) -> dict[int, int]:
    found = conn.execute(
        """
        SELECT cs.skill_id, MAX(cs.target_level) target
        FROM assignments a
        JOIN course_skills cs ON cs.course_code=a.course_code
        WHERE a.employee_id=? AND a.status!='exempted'
        GROUP BY cs.skill_id
        """,
        (employee_id,),
    ).fetchall()
    return {int(item["skill_id"]): int(item["target"]) for item in found}


def _recommended_courses(conn, employee_id, skill_id) -> list[dict]:
    found = conn.execute(
        """
        SELECT cs.course_code, cs.target_level, c.title
        FROM course_skills cs JOIN courses c ON c.course_code=cs.course_code
        WHERE cs.skill_id=? AND c.status='published'
        ORDER BY cs.target_level DESC, c.title
        """,
        (skill_id,),
    ).fetchall()
    result = []
    for item in found:
        latest = conn.execute(
            "SELECT status FROM assignments WHERE employee_id=? AND course_code=? "
            "ORDER BY cycle DESC LIMIT 1",
            (employee_id, item["course_code"]),
        ).fetchone()
        if latest and latest["status"] in ("completed", "exempted"):
            continue
        result.append(dict(item))
    return result


def gap_analysis(employee_id) -> dict:
    with connection() as conn:
        employee = _require_employee(conn, employee_id)
        targets = _targets_for(conn, employee["employee_id"])
        levels = {
            int(item["skill_id"]): int(item["level"]) for item in conn.execute(
                "SELECT skill_id, level FROM employee_skills WHERE employee_id=?",
                (employee["employee_id"],),
            ).fetchall()
        }
        skills_out = []
        for skill_id, target in sorted(targets.items()):
            skill = conn.execute(
                "SELECT code,name,category FROM skills WHERE id=?", (skill_id,)
            ).fetchone()
            if not skill:
                continue
            current = levels.get(skill_id, 0)
            gap = max(0, target - current)
            skills_out.append({
                "skill_id": skill_id, "skill_code": skill["code"],
                "skill_name": skill["name"], "category": skill["category"],
                "target_level": target, "current_level": current,
                "current_level_name": LEVEL_NAMES.get(current, "None"),
                "gap": gap, "status": "met" if gap == 0 else "gap",
                "recommended_courses": (
                    _recommended_courses(conn, employee["employee_id"], skill_id)
                    if gap else []
                ),
            })
    met = sum(1 for item in skills_out if item["status"] == "met")
    tracked = len(skills_out)
    return {
        "employee_id": employee["employee_id"],
        "skills": skills_out,
        "summary": {
            "skills_tracked": tracked, "met": met,
            "gaps": tracked - met,
            "coverage_percent": round(100 * met / tracked, 1) if tracked else 100.0,
        },
    }


def team_gaps(employee_ids) -> list[dict]:
    """Aggregate gaps across a team for coaching conversations (not scoring)."""
    ids = [str(item) for item in (employee_ids or []) if item]
    if not ids:
        return []
    with connection() as conn:
        agg: dict[int, dict] = {}
        for employee_id in ids:
            employee = conn.execute(
                "SELECT 1 FROM employees WHERE employee_id=?", (employee_id,)
            ).fetchone()
            if not employee:
                continue
            targets = _targets_for(conn, employee_id)
            levels = {
                int(item["skill_id"]): int(item["level"]) for item in conn.execute(
                    "SELECT skill_id, level FROM employee_skills WHERE employee_id=?",
                    (employee_id,),
                ).fetchall()
            }
            for skill_id, target in targets.items():
                bucket = agg.setdefault(skill_id, {
                    "skill_id": skill_id, "tracked": 0, "with_gap": 0, "gap_total": 0,
                })
                bucket["tracked"] += 1
                gap = target - levels.get(skill_id, 0)
                if gap > 0:
                    bucket["with_gap"] += 1
                    bucket["gap_total"] += gap
        result = []
        for bucket in agg.values():
            skill = conn.execute(
                "SELECT code,name,category FROM skills WHERE id=?",
                (bucket["skill_id"],),
            ).fetchone()
            if not skill:
                continue
            result.append({
                **bucket, "skill_code": skill["code"],
                "skill_name": skill["name"], "category": skill["category"],
                "average_gap": round(bucket["gap_total"] / bucket["with_gap"], 1)
                if bucket["with_gap"] else 0,
            })
    return sorted(result, key=lambda item: (-item["with_gap"], item["skill_name"]))


__all__ = [
    "LEVEL_NAMES", "SKILL_SOURCES", "award_for_completion", "course_skills",
    "create_skill", "delete_skill", "employee_profile", "gap_analysis",
    "get_skill", "list_skills", "map_course_skill", "set_employee_skill",
    "team_gaps", "unmap_course_skill", "update_skill",
]
