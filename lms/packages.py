"""Declarative course packages: signed export/import (v0.7.0).

A package is a JSON manifest describing one course completely — metadata,
modules, lessons (including transcripts/alt text and quiz questions) — plus a
content hash and an HMAC signature over the canonical manifest. Binary media
is referenced by checksum, not embedded; on import a referenced upload is
re-linked when a file with the same checksum already exists locally,
otherwise the video lesson is left unattached for the author to re-upload.

Imports always land as *draft* courses and never overwrite an existing
course. Re-importing the identical manifest is idempotent
(``deduplicated: true``) via the unique content hash, which is also the
groundwork for offline signed packs: a learner client can verify a pack
offline with the same canonicalisation used here.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone

from . import content
from .audit import record
from .config import get_settings
from .db import connection

FORMAT_VERSION = 1
_MAX_MANIFEST_BYTES = 5_000_000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize(value):
    # JSON round-trips through other runtimes turn 70.0 into 70 (JavaScript);
    # canonicalise integral floats to ints so a pack signed here verifies
    # there and back. Booleans must be checked before numbers (bool < int).
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _normalize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    return value


def canonical(value) -> str:
    return json.dumps(_normalize(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


def content_hash(manifest: dict) -> str:
    return hashlib.sha256(canonical(manifest).encode("utf-8")).hexdigest()


def sign(manifest: dict) -> str:
    key = get_settings().media_key.encode()
    return hmac.new(key, canonical(manifest).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _media_ref(conn, media_id):
    if not media_id:
        return None
    found = conn.execute(
        "SELECT filename,content_type,kind,checksum,size_bytes FROM media WHERE id=?",
        (int(media_id),)).fetchone()
    return dict(found) if found else None


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def export_course(course_code: str, actor: str = "system") -> dict:
    course_code = str(course_code).strip().upper()
    with connection() as conn:
        course = conn.execute(
            "SELECT * FROM courses WHERE course_code=?", (course_code,)
        ).fetchone()
        if not course:
            raise ValueError(f"Unknown course: {course_code}")
        course = dict(course)
        modules_out = []
        for module in conn.execute(
            "SELECT * FROM course_modules WHERE course_code=? ORDER BY position, id",
            (course_code,),
        ).fetchall():
            lessons_out = []
            for lesson in conn.execute(
                "SELECT * FROM lessons WHERE module_id=? ORDER BY position, id",
                (module["id"],),
            ).fetchall():
                entry = {
                    "title": lesson["title"],
                    "lesson_type": lesson["lesson_type"],
                    "content": lesson["content"] or "",
                    "duration_minutes": int(lesson["duration_minutes"] or 0),
                    "position": int(lesson["position"] or 0),
                    "is_required": bool(lesson["is_required"]),
                    "quiz_pass_score": float(lesson["quiz_pass_score"] or 0),
                    "alt_text": lesson["alt_text"] or "",
                    "transcript": lesson["transcript"] or "",
                    "media_ref": _media_ref(conn, lesson["media_id"]),
                    "questions": [],
                }
                if lesson["lesson_type"] == "quiz":
                    for question in conn.execute(
                        "SELECT prompt,options_json,correct_index,explanation,position "
                        "FROM quiz_questions WHERE lesson_id=? ORDER BY position, id",
                        (lesson["id"],),
                    ).fetchall():
                        entry["questions"].append({
                            "prompt": question["prompt"],
                            "options": json.loads(question["options_json"] or "[]"),
                            "correct_index": int(question["correct_index"] or 0),
                            "explanation": question["explanation"] or "",
                            "position": int(question["position"] or 0),
                        })
                lessons_out.append(entry)
            modules_out.append({
                "title": module["title"], "summary": module["summary"] or "",
                "position": int(module["position"] or 0),
                "lessons": lessons_out,
            })
        manifest = {
            "format_version": FORMAT_VERSION,
            "exported_at": _now(),
            "course": {
                "course_code": course["course_code"],
                "title": course["title"],
                "description": course["description"] or "",
                "category": course["category"] or "General",
                "duration_minutes": int(course["duration_minutes"] or 0),
                "mandatory": bool(course["mandatory"]),
                "version": course["version"] or "1.0",
                "recertification_days": int(course["recertification_days"] or 0),
                "passing_score": course["passing_score"],
                "content_url": course["content_url"] or "",
                "summary": course["summary"] or "",
                "level": course["level"] or "All levels",
                "language": course["language"] or "en",
                "thumbnail_url": course["thumbnail_url"] or "",
                "thumbnail_alt_text": course["thumbnail_alt_text"] or "",
                "thumbnail_ref": _media_ref(conn, course["thumbnail_media_id"]),
                "author": course["author"] or "",
                "objectives": course["objectives"] or "",
                "tags": course["tags"] or "",
                "prerequisite_codes": course["prerequisite_codes"] or "",
                "active": bool(course["active"]),
            },
            "modules": modules_out,
        }
        digest = content_hash(manifest)
        pack = {
            "format_version": FORMAT_VERSION,
            "package_id": f"{course_code}@{digest[:16]}",
            "content_hash": digest,
            "signature": sign(manifest),
            "manifest": manifest,
        }
        record("CoursePackageExported", actor, "course", course_code,
               {"package_id": pack["package_id"], "content_hash": digest},
               conn=conn)
        return pack


def verify_pack(pack: dict) -> dict:
    """Verify hash + signature of a signed pack. Returns the verdict."""
    if not isinstance(pack, dict) or not isinstance(pack.get("manifest"), dict):
        return {"valid": False, "reason": "pack must carry a manifest object"}
    manifest = pack["manifest"]
    digest = content_hash(manifest)
    if pack.get("content_hash") != digest:
        return {"valid": False, "reason": "content_hash does not match manifest",
                "content_hash": digest}
    if not hmac.compare_digest(str(pack.get("signature") or ""), sign(manifest)):
        return {"valid": False, "reason": "signature is invalid",
                "content_hash": digest}
    return {"valid": True, "reason": "", "content_hash": digest,
            "package_id": pack.get("package_id", ""),
            "course_code": (manifest.get("course") or {}).get("course_code", "")}


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def _find_media_by_checksum(conn, media_ref):
    if not isinstance(media_ref, dict) or not media_ref.get("checksum"):
        return None
    found = conn.execute(
        "SELECT id FROM media WHERE checksum=? ORDER BY id LIMIT 1",
        (str(media_ref["checksum"]),),
    ).fetchone()
    return int(found["id"]) if found else None


def import_package(data: dict, actor: str = "admin") -> dict:
    if not isinstance(data, dict):
        raise ValueError("Package must be a JSON object")
    if len(canonical(data)) > _MAX_MANIFEST_BYTES:
        raise ValueError("Package manifest is too large")
    signed = "manifest" in data
    manifest = data.get("manifest") if signed else data
    if not isinstance(manifest, dict):
        raise ValueError("Package manifest must be an object")
    if signed:
        verdict = verify_pack(data)
        if not verdict["valid"]:
            raise ValueError(f"Package verification failed: {verdict['reason']}")
    if manifest.get("format_version") != FORMAT_VERSION:
        raise ValueError(f"Unsupported package format_version: "
                         f"{manifest.get('format_version')!r}")
    course_in = manifest.get("course") or {}
    course_code = str(course_in.get("course_code", "")).strip().upper()
    title = str(course_in.get("title", "")).strip()
    if not course_code or not title:
        raise ValueError("Package course needs course_code and title")
    digest = content_hash(manifest)
    package_id = f"{course_code}@{digest[:16]}"
    level = str(course_in.get("level", "All levels"))
    if level not in content.LEVELS:
        level = "All levels"

    with connection() as conn:
        existing = conn.execute(
            "SELECT course_code, package_id FROM course_packages WHERE content_hash=?",
            (digest,),
        ).fetchone()
        if existing:
            return {"deduplicated": True, "package_id": existing["package_id"],
                    "course_code": existing["course_code"],
                    "content_hash": digest}
        if conn.execute("SELECT 1 FROM courses WHERE course_code=?",
                        (course_code,)).fetchone():
            raise ValueError(
                "Course already exists; package import does not overwrite "
                "existing courses")
        passing = course_in.get("passing_score")
        conn.execute(
            """
            INSERT INTO courses(course_code,title,description,category,
              duration_minutes,mandatory,version,recertification_days,
              passing_score,content_url,summary,level,language,thumbnail_url,
              thumbnail_media_id,thumbnail_alt_text,author,objectives,tags,
              status,prerequisite_codes,active,updated_by)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (course_code, title, str(course_in.get("description", "")),
             str(course_in.get("category", "General")) or "General",
             int(course_in.get("duration_minutes", 30) or 30),
             1 if course_in.get("mandatory") else 0,
             str(course_in.get("version", "1.0")), 
             int(course_in.get("recertification_days", 0) or 0),
             (float(passing) if passing not in (None, "") else None),
             str(course_in.get("content_url", "")),
             str(course_in.get("summary", "")), level,
             str(course_in.get("language", "en")) or "en",
             str(course_in.get("thumbnail_url", "")),
             _find_media_by_checksum(conn, course_in.get("thumbnail_ref")),
             str(course_in.get("thumbnail_alt_text", "")),
             str(course_in.get("author", "")),
             str(course_in.get("objectives", "")),
             str(course_in.get("tags", "")),
             "draft",
             str(course_in.get("prerequisite_codes", "")),
             1 if course_in.get("active", True) else 0, actor),
        )
        for module_in in manifest.get("modules") or []:
            if not isinstance(module_in, dict):
                continue
            cur = conn.execute(
                "INSERT INTO course_modules(course_code,title,summary,position) "
                "VALUES(?,?,?,?)",
                (course_code, str(module_in.get("title", "Module")).strip() or "Module",
                 str(module_in.get("summary", "")),
                 int(module_in.get("position", 0) or 0)),
            )
            module_id = int(cur.lastrowid)
            for lesson_in in module_in.get("lessons") or []:
                if not isinstance(lesson_in, dict):
                    continue
                lesson_type = str(lesson_in.get("lesson_type", "text")).strip().lower()
                if lesson_type not in content.LESSON_TYPES:
                    raise ValueError(f"Unknown lesson_type in package: {lesson_type}")
                media_id = _find_media_by_checksum(conn, lesson_in.get("media_ref")) \
                    if lesson_type == "video" else None
                cur = conn.execute(
                    """
                    INSERT INTO lessons(module_id,course_code,title,lesson_type,
                      content,media_id,duration_minutes,position,is_required,
                      quiz_pass_score,alt_text,transcript)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (module_id, course_code,
                     str(lesson_in.get("title", "Lesson")).strip() or "Lesson",
                     lesson_type, str(lesson_in.get("content", "")), media_id,
                     int(lesson_in.get("duration_minutes", 0) or 0),
                     int(lesson_in.get("position", 0) or 0),
                     1 if lesson_in.get("is_required", True) else 0,
                     float(lesson_in.get("quiz_pass_score", 70) or 70),
                     str(lesson_in.get("alt_text", ""))[:500],
                     str(lesson_in.get("transcript", ""))[:20000]),
                )
                lesson_id = int(cur.lastrowid)
                for question_in in lesson_in.get("questions") or []:
                    if not isinstance(question_in, dict):
                        continue
                    options = question_in.get("options") or []
                    if not isinstance(options, list) or not (
                            2 <= len(options) <= 8):
                        raise ValueError("Package quiz question needs 2-8 options")
                    correct = int(question_in.get("correct_index", 0) or 0)
                    if not 0 <= correct < len(options):
                        raise ValueError("Package quiz question correct_index out of range")
                    conn.execute(
                        "INSERT INTO quiz_questions(lesson_id,prompt,options_json,"
                        "correct_index,explanation,position) VALUES(?,?,?,?,?,?)",
                        (lesson_id, str(question_in.get("prompt", "")).strip(),
                         json.dumps([str(o) for o in options]), correct,
                         str(question_in.get("explanation", "")),
                         int(question_in.get("position", 0) or 0)),
                    )
        conn.execute(
            "INSERT INTO course_packages(course_code,package_id,version,"
            "content_hash,manifest_json,imported_by) VALUES(?,?,?,?,?,?)",
            (course_code, package_id, str(course_in.get("version", "1.0")),
             digest, canonical(manifest)[:_MAX_MANIFEST_BYTES], actor),
        )
        record("CoursePackageImported", actor, "course", course_code,
               {"package_id": package_id, "content_hash": digest,
                "status": "draft"}, conn=conn)
    detail = content.get_course_detail(course_code, actor=actor,
                                       include_unpublished=True)
    return {"deduplicated": False, "package_id": package_id,
            "course_code": course_code, "content_hash": digest,
            "course": detail}


__all__ = ["FORMAT_VERSION", "canonical", "content_hash", "export_course",
           "import_package", "sign", "verify_pack"]
