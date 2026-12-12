"""v0.7.0 tests: media signing key, course packages, sync ledger, snapshots
and the hash-chained gradebook export."""

import copy
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from lms import api, config, content, engagement, media, packages, syncing
from lms.db import SCHEMA_VERSION, connection, init_db, schema_version
from lms.seed import seed

SECRET = "test-secret-not-for-production-0123456789"
MEDIA_SECRET = "media-signing-secret-for-tests-0123456789"

MANAGED_ENV = (
    "LMS_DB_PATH", "LMS_DATA_DIR", "LMS_MEDIA_DIR", "LMS_DEMO_MODE",
    "LMS_RATE_LIMIT_PER_MINUTE", "LMS_SESSION_SECRET", "LMS_SEED_ON_START",
    "LMS_HOST", "LMS_PORT", "LMS_MEDIA_SIGNING_SECRET",
    "LMS_AUTH_MODE", "LMS_PROXY_SECRET", "LMS_PROXY_ROLE_GROUPS",
    "LMS_TRUSTED_PROXIES", "LMS_SMTP_HOST", "LMS_SMTP_FROM",
)


class IsolatedV7Db(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in MANAGED_ENV}
        self.tmp = Path(tempfile.mkdtemp(prefix="lms-v7-"))
        for key in ("LMS_AUTH_MODE", "LMS_PROXY_SECRET", "LMS_PROXY_ROLE_GROUPS",
                    "LMS_TRUSTED_PROXIES", "LMS_SMTP_HOST", "LMS_SMTP_FROM",
                    "LMS_MEDIA_SIGNING_SECRET"):
            os.environ.pop(key, None)
        os.environ.update({
            "LMS_DB_PATH": str(self.tmp / "lms.db"),
            "LMS_DATA_DIR": str(self.tmp),
            "LMS_MEDIA_DIR": str(self.tmp / "media"),
            "LMS_DEMO_MODE": "true",
            "LMS_RATE_LIMIT_PER_MINUTE": "0",
            "LMS_SESSION_SECRET": SECRET,
            "LMS_SEED_ON_START": "true",
        })
        config.reset_settings()
        init_db()
        seed()

    def tearDown(self):
        config.reset_settings()
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        config.reset_settings()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, method, path, body=None, role="platform_admin", actor="demo-admin"):
        parsed = urlparse(path)
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        return api.handle(
            method, "/api/v1" + parsed.path, query, body or {},
            {"role": role, "actor": actor},
        )

    def quiz_lesson(self, course_code="SEC-101"):
        with connection() as conn:
            found = conn.execute(
                "SELECT id FROM lessons WHERE course_code=? AND lesson_type='quiz' "
                "ORDER BY position, id LIMIT 1", (course_code,),
            ).fetchone()
        return int(found["id"])

    def attempt_count(self, employee_id="E1003"):
        with connection() as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM quiz_attempts WHERE employee_id=?",
                (employee_id,),
            ).fetchone()[0]


class SchemaTests(IsolatedV7Db):
    def test_schema_version_is_current(self):
        self.assertEqual(schema_version(), SCHEMA_VERSION)
        self.assertGreaterEqual(SCHEMA_VERSION, 8)

    def test_v7_tables_and_columns_exist(self):
        with connection() as conn:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"course_packages", "sync_events"} <= tables)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(quiz_attempts)")}
            self.assertTrue({"client_attempt_id", "question_snapshot_json"} <= cols)

    def test_meta_reports_v7(self):
        self.assertEqual(self.call("GET", "/meta").payload["version"], "0.7.0")


class MediaKeyTests(IsolatedV7Db):
    def test_media_key_falls_back_to_session_secret(self):
        settings = config.load_settings({"LMS_SESSION_SECRET": SECRET})
        self.assertEqual(settings.media_key, SECRET)

    def test_dedicated_media_secret_wins_and_must_be_long(self):
        settings = config.load_settings({
            "LMS_SESSION_SECRET": SECRET, "LMS_MEDIA_SIGNING_SECRET": MEDIA_SECRET})
        self.assertEqual(settings.media_key, MEDIA_SECRET)
        with self.assertRaises(ValueError):
            config.load_settings({"LMS_MEDIA_SIGNING_SECRET": "short"})

    def test_actor_bound_signature(self):
        bound = urlparse(media.url_for(5, actor="E1003"))
        params = {k: v[0] for k, v in parse_qs(bound.query).items()}
        self.assertEqual(params["actor"], "E1003")
        self.assertTrue(media.verify(5, params["exp"], params["sig"], "E1003"))
        self.assertFalse(media.verify(5, params["exp"], params["sig"], "E1004"))
        self.assertFalse(media.verify(5, params["exp"], params["sig"], ""))
        plain = urlparse(media.url_for(5))
        plain_params = {k: v[0] for k, v in parse_qs(plain.query).items()}
        self.assertTrue(media.verify(5, plain_params["exp"], plain_params["sig"]))

    def test_media_secret_changes_signature(self):
        before = media.url_for(7)
        os.environ["LMS_MEDIA_SIGNING_SECRET"] = MEDIA_SECRET
        config.reset_settings()
        try:
            after = media.url_for(7)
            self.assertNotEqual(before, after)
        finally:
            os.environ.pop("LMS_MEDIA_SIGNING_SECRET", None)
            config.reset_settings()


class PackageTests(IsolatedV7Db):
    def test_export_and_verify(self):
        pack = packages.export_course("SEC-101", "E1004")
        self.assertEqual(pack["format_version"], 1)
        self.assertTrue(pack["package_id"].startswith("SEC-101@"))
        self.assertTrue(packages.verify_pack(pack)["valid"])
        manifest = pack["manifest"]
        self.assertEqual(manifest["course"]["course_code"], "SEC-101")
        self.assertEqual(len(manifest["modules"]), 2)
        quiz = [lesson for module in manifest["modules"]
                for lesson in module["lessons"] if lesson["lesson_type"] == "quiz"][0]
        self.assertEqual(len(quiz["questions"]), 3)
        youtube = [lesson for module in manifest["modules"]
                   for lesson in module["lessons"]
                   if lesson["lesson_type"] == "youtube"][0]
        self.assertTrue(youtube["transcript"])

    def test_pack_survives_json_number_roundtrip(self):
        # JavaScript turns 70.0 into 70; canonicalisation must agree.
        pack = packages.export_course("SEC-101", "E1004")
        roundtripped = json.loads(json.dumps(pack))
        for module in roundtripped["manifest"]["modules"]:
            for lesson in module["lessons"]:
                if isinstance(lesson.get("quiz_pass_score"), float) \
                        and lesson["quiz_pass_score"].is_integer():
                    lesson["quiz_pass_score"] = int(lesson["quiz_pass_score"])
        self.assertTrue(packages.verify_pack(roundtripped)["valid"])

    def test_tampered_pack_fails_verification(self):
        pack = packages.export_course("SEC-101", "E1004")
        tampered = copy.deepcopy(pack)
        tampered["manifest"]["course"]["title"] = "Forged title"
        self.assertFalse(packages.verify_pack(tampered)["valid"])
        with self.assertRaises(ValueError):
            packages.import_package(tampered, "E1004")

    def test_import_creates_draft_and_is_idempotent(self):
        pack = packages.export_course("SEC-101", "E1004")
        manifest = copy.deepcopy(pack["manifest"])
        manifest["course"]["course_code"] = "PKG-101"
        result = packages.import_package(manifest, "E1004")
        self.assertFalse(result["deduplicated"])
        detail = content.get_course_detail("PKG-101", actor="E1004",
                                           include_unpublished=True)
        self.assertEqual(detail["status"], "draft")
        self.assertEqual(detail["lesson_count"], 4)
        again = packages.import_package(manifest, "E1004")
        self.assertTrue(again["deduplicated"])
        with connection() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM courses WHERE course_code='PKG-101'"
            ).fetchone()[0]
        self.assertEqual(count, 1)
        # Imported draft passes the accessibility gate and can publish.
        self.assertEqual(content.accessibility_report("PKG-101")["errors"], [])
        content.update_course("PKG-101", {"status": "published"}, "E1004")

    def test_import_never_overwrites_existing_course(self):
        pack = packages.export_course("SEC-101", "E1004")
        with self.assertRaises(ValueError):
            packages.import_package(pack, "E1004")

    def test_package_api_permissions(self):
        self.assertEqual(self.call(
            "GET", "/courses/SEC-101/package", role="learner",
            actor="E1003").status, 403)
        exported = self.call("GET", "/courses/SEC-101/package",
                             role="instructor", actor="E1004")
        self.assertEqual(exported.status, 200)
        verified = self.call("POST", "/packages/verify",
                             {"package": exported.payload},
                             role="instructor", actor="E1004")
        self.assertTrue(verified.payload["valid"])


class SyncTests(IsolatedV7Db):
    def quiz_event(self, event_id="evt-quiz-0001"):
        return {"client_event_id": event_id, "type": "quiz_attempt",
                "lesson_id": self.quiz_lesson("SEC-101"), "answers": [1, 1, 1]}

    def test_quiz_event_applied_once(self):
        before = self.attempt_count()
        first = syncing.apply_event("E1003", self.quiz_event(), "E1003")
        self.assertEqual(first["result"]["score"], 100.0)
        self.assertFalse(first["deduplicated"])
        self.assertEqual(self.attempt_count(), before + 1)
        second = syncing.apply_event("E1003", self.quiz_event(), "E1003")
        self.assertTrue(second["deduplicated"])
        self.assertEqual(self.attempt_count(), before + 1)

    def test_client_event_id_cannot_switch_employee(self):
        syncing.apply_event("E1003", self.quiz_event(), "E1003")
        hijack = syncing.apply_event("E1001", self.quiz_event(), "E1001")
        self.assertIn("error", hijack)

    def test_batch_partial_failure(self):
        with connection() as conn:
            text_lesson = conn.execute(
                "SELECT id FROM lessons WHERE course_code='SEC-101' "
                "AND lesson_type='text' ORDER BY position, id LIMIT 1"
            ).fetchone()["id"]
        batch = syncing.apply_batch("E1003", [
            {"client_event_id": "evt-prog-0001", "type": "lesson_progress",
             "lesson_id": int(text_lesson), "completed": True},
            {"client_event_id": "evt-bad-00001", "type": "teleport",
             "lesson_id": int(text_lesson)},
        ], "E1003")
        self.assertEqual(batch["applied"], 1)
        self.assertEqual(batch["errors"], 1)

    def test_unenrolled_sync_event_errors_without_storing(self):
        event = {"client_event_id": "evt-mgr-00001", "type": "quiz_attempt",
                 "lesson_id": self.quiz_lesson("MGR-101"), "answers": [1, 0]}
        result = syncing.apply_event("E1003", event, "E1003")
        self.assertIn("error", result)
        with connection() as conn:
            stored = conn.execute("SELECT COUNT(*) FROM sync_events").fetchone()[0]
        self.assertEqual(stored, 0)

    def test_sync_api_ownership(self):
        result = self.call("POST", "/sync/events", {
            **self.quiz_event("evt-api-00001"), "employee_id": "E1003",
        }, role="learner", actor="E1001")
        self.assertEqual(result.status, 403)


class SnapshotTests(IsolatedV7Db):
    def test_snapshot_survives_question_edit(self):
        quiz_id = self.quiz_lesson("SEC-101")
        content.submit_quiz("E1003", quiz_id, [1, 1, 1], actor="E1003",
                            client_attempt_id="attempt-seed-1")
        with connection() as conn:
            attempt = conn.execute(
                "SELECT question_snapshot_json, score FROM quiz_attempts "
                "WHERE client_attempt_id='attempt-seed-1'").fetchone()
            question = conn.execute(
                "SELECT id FROM quiz_questions WHERE lesson_id=? "
                "ORDER BY position, id LIMIT 1", (quiz_id,)).fetchone()
        snapshot = json.loads(attempt["question_snapshot_json"])
        self.assertIn("phishing", snapshot["questions"][0]["prompt"].lower())
        self.assertEqual(snapshot["questions"][0]["correct_index"], 1)
        self.assertEqual(snapshot["pass_score"], 70.0)
        content.update_question(int(question["id"]), {"correct_index": 0}, "E1004")
        with connection() as conn:
            stored = conn.execute(
                "SELECT question_snapshot_json FROM quiz_attempts "
                "WHERE client_attempt_id='attempt-seed-1'").fetchone()[0]
        self.assertEqual(json.loads(stored)["questions"][0]["correct_index"], 1)
        grade = engagement.gradebook("E1003")
        sec = next(item for item in grade if item["course_code"] == "SEC-101")
        self.assertEqual(sec["score"], 100.0)

    def test_submit_quiz_client_id_dedupe(self):
        quiz_id = self.quiz_lesson("SEC-101")
        before = self.attempt_count()
        first = content.submit_quiz("E1003", quiz_id, [1, 1, 1], actor="E1003",
                                    client_attempt_id="attempt-dup-0001")
        second = content.submit_quiz("E1003", quiz_id, [0, 0, 0], actor="E1003",
                                     client_attempt_id="attempt-dup-0001")
        self.assertFalse(first.get("deduplicated"))
        self.assertTrue(second["deduplicated"])
        self.assertEqual(second["score"], 100.0)
        self.assertEqual(self.attempt_count(), before + 1)


class GradebookExportTests(IsolatedV7Db):
    def test_export_contains_verification_and_grades(self):
        result = self.call("GET", "/reports/gradebook-export", role="auditor")
        self.assertEqual(result.status, 200)
        self.assertTrue(result.payload["audit"]["verification"]["valid"])
        self.assertTrue(result.payload["audit"]["chain_head"])
        meera = next(item for item in result.payload["employees"]
                     if item["employee_id"] == "E1003")
        self.assertTrue(meera["grades"])

    def test_export_permissions_and_manager_scope(self):
        self.assertEqual(self.call("GET", "/reports/gradebook-export",
                                   role="learner", actor="E1003").status, 403)
        manager = self.call("GET", "/reports/gradebook-export",
                            role="manager", actor="E1002")
        ids = [item["employee_id"] for item in manager.payload["employees"]]
        self.assertIn("E1003", ids)
        self.assertNotIn("E1001", ids)


if __name__ == "__main__":
    unittest.main()
