"""v0.6.0 tests: skills/mastery, accessibility gate, hash-chained audit and
the audit-fix pass (cohort operators, stale jobs, replay persistence, guards).
"""

import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from lms import (api, audit as audit_chain, config, content, email, engagement,
                 hris, identity, jobs, notifications, reports, services, skills)
from lms.db import SCHEMA_VERSION, connection, init_db, schema_version
from lms.seed import seed

SECRET = "test-secret-not-for-production-0123456789"
PROXY_SECRET = "proxy-shared-secret-for-tests-0123456789"

MANAGED_ENV = (
    "LMS_DB_PATH", "LMS_DATA_DIR", "LMS_MEDIA_DIR", "LMS_DEMO_MODE",
    "LMS_RATE_LIMIT_PER_MINUTE", "LMS_SESSION_SECRET", "LMS_SEED_ON_START",
    "LMS_HOST", "LMS_PORT",
    "LMS_AUTH_MODE", "LMS_PROXY_SECRET", "LMS_PROXY_ROLE_GROUPS",
    "LMS_TRUSTED_PROXIES", "LMS_SMTP_HOST", "LMS_SMTP_FROM",
)

HEADER = (
    "employee_id,user_name,first_name,last_name,display_name,work_email,"
    "employment_status,hire_date,termination_date,manager_employee_id,"
    "legal_entity,business_unit,department,location,job_code,job_title,"
    "job_family,grade,worker_type,country,time_zone,locale,cost_center,"
    "source_last_modified_at"
)


def _extract():
    body = [
        "E1001,asha.sharma,Asha,Sharma,Asha Sharma,asha.sharma@example.com,"
        "active,2026-01-10,,,Nagarro,Technology,Engineering,Gurgaon,ENG-SSE,"
        "Senior Engineer,Engineering,G6,employee,India,Asia/Kolkata,en-IN,CC100,2026-11-16T00:00:00Z",
        "E1002,vikram.singh,Vikram,Singh,Vikram Singh,vikram.singh@example.com,"
        "active,2024-05-01,,,Nagarro,Technology,Engineering,Gurgaon,ENG-MGR,"
        "Engineering Manager,Engineering,G8,employee,India,Asia/Kolkata,en-IN,CC100,2026-11-16T00:00:00Z",
        "E1003,meera.iyer,Meera,Iyer,Meera Iyer,meera.iyer@example.com,"
        "active,2025-03-18,,E1002,Nagarro,Technology,Engineering,Bengaluru,ENG-SE,"
        "Engineer,Engineering,G5,employee,India,Asia/Kolkata,en-IN,CC101,2026-11-16T00:00:00Z",
        "E1004,daniel.kim,Daniel,Kim,Daniel Kim,daniel.kim@example.com,"
        "active,2023-07-12,,E1002,Nagarro,People,Learning,Remote,TRN-001,"
        "Learning Instructor,Learning,G7,employee,India,Asia/Kolkata,en-IN,CC200,2026-11-16T00:00:00Z",
    ]
    return "\n".join([HEADER] + body) + "\n"


class IsolatedV6Db(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in MANAGED_ENV}
        self.tmp = Path(tempfile.mkdtemp(prefix="lms-v6-"))
        for key in ("LMS_AUTH_MODE", "LMS_PROXY_SECRET", "LMS_PROXY_ROLE_GROUPS",
                    "LMS_TRUSTED_PROXIES", "LMS_SMTP_HOST", "LMS_SMTP_FROM"):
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
        identity.reset_nonce_cache()
        init_db()
        seed()
        identity.reset_nonce_cache()

    def tearDown(self):
        identity.reset_nonce_cache()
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

    def review_row(self, employee_id, lesson_id):
        with connection() as conn:
            found = conn.execute(
                "SELECT * FROM review_schedules WHERE employee_id=? AND lesson_id=?",
                (employee_id, lesson_id),
            ).fetchone()
        return dict(found) if found else None


class SchemaTests(IsolatedV6Db):
    def test_schema_version_is_current(self):
        self.assertEqual(schema_version(), SCHEMA_VERSION)
        self.assertGreaterEqual(SCHEMA_VERSION, 7)

    def test_v6_tables_and_columns_exist(self):
        with connection() as conn:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"skills", "course_skills", "employee_skills",
                             "review_schedules", "proxy_nonces"} <= tables)
            lesson_cols = {r[1] for r in conn.execute("PRAGMA table_info(lessons)")}
            self.assertTrue({"alt_text", "transcript"} <= lesson_cols)
            audit_cols = {r[1] for r in conn.execute("PRAGMA table_info(audit_events)")}
            self.assertTrue({"prev_hash", "entry_hash"} <= audit_cols)

    def test_meta_reports_v6(self):
        result = self.call("GET", "/meta")
        self.assertEqual(result.payload["version"], "0.9.0")


class AuditFixDomainTests(IsolatedV6Db):
    def test_cohort_negative_operators(self):
        member = services.get_employee("E1003")  # in ENG-TEAM and ALL-STAFF
        outsider = services.get_employee("E1004")  # only ALL-STAFF
        self.assertFalse(services.policy_matches(member, {
            "attribute": "cohort", "operator": "not_equals", "value": "ENG-TEAM"}))
        self.assertTrue(services.policy_matches(member, {
            "attribute": "cohort", "operator": "not_equals", "value": "NOPE"}))
        self.assertTrue(services.policy_matches(outsider, {
            "attribute": "cohort", "operator": "not_equals", "value": "ENG-TEAM"}))
        self.assertFalse(services.policy_matches(member, {
            "attribute": "cohort", "operator": "not_contains", "value": "ENG"}))
        self.assertTrue(services.policy_matches(member, {
            "attribute": "cohort", "operator": "not_in", "value": "NOPE|OTHER"}))
        self.assertFalse(services.policy_matches(member, {
            "attribute": "cohort_name", "operator": "not_equals",
            "value": "Engineering team"}))

    def test_extend_due_date_is_bounded(self):
        with self.assertRaises(ValueError):
            services.extend_due_date("E1003", "SEC-101", "9999-01-01", "demo-admin")

    def test_draft_course_cannot_be_assigned(self):
        content.create_course({
            "course_code": "DRAFT-6", "title": "Draft", "status": "draft",
        }, "demo-admin")
        with self.assertRaises(ValueError):
            services.assign_course("E1003", "DRAFT-6", actor="demo-admin")

    def test_apply_policies_starts_next_cycle(self):
        services.complete_assignment("E1003", "ENG-201", 90, "E1003")
        created = services.apply_policies(["E1003"], actor="demo-admin")
        self.assertGreaterEqual(created, 1)
        with connection() as conn:
            latest = conn.execute(
                "SELECT cycle, status FROM assignments WHERE employee_id='E1003' "
                "AND course_code='ENG-201' ORDER BY cycle DESC LIMIT 1"
            ).fetchone()
        self.assertEqual((latest["cycle"], latest["status"]), (2, "assigned"))

    def test_hris_preserves_privileged_grants(self):
        result = hris.apply(_extract(), mode="full", actor="integration_operator")
        self.assertEqual(result["status"], "applied")
        roles = {r["role"] for r in services.get_employee("E1004")["roles"]}
        self.assertIn("learning_admin", roles)
        self.assertIn("instructor", roles)

    def test_external_video_url_rejected(self):
        module = content.create_module("SEC-101", {"title": "Extra"}, "E1004")
        with self.assertRaises(ValueError):
            content.create_lesson(module["id"], {
                "title": "Bad video", "lesson_type": "video",
                "content": "https://cdn.example.test/clip.mp4",
            }, "E1004")

    def test_unenrolled_progress_and_quiz_rejected(self):
        quiz_id = self.quiz_lesson("MGR-101")  # E1003 has no MGR-101 assignment
        with self.assertRaises(ValueError):
            content.record_lesson_progress("E1003", quiz_id, completed=True,
                                           actor="E1003")
        with self.assertRaises(ValueError):
            content.submit_quiz("E1003", quiz_id, [0, 0], actor="E1003")

    def test_prerequisites_enforced_on_self_enrol(self):
        content.create_course({
            "course_code": "ADV-6", "title": "Advanced", "status": "published",
            "prerequisite_codes": "SEC-101",
        }, "demo-admin")
        with self.assertRaises(ValueError):
            content.enroll("E1003", "ADV-6", actor="E1003")
        services.complete_assignment("E1003", "SEC-101", 90, "E1003")
        enrolled = content.enroll("E1003", "ADV-6", actor="E1003")
        self.assertEqual(enrolled["course_code"], "ADV-6")
        with self.assertRaises(ValueError):
            content.create_course({
                "course_code": "BAD-6", "title": "Bad", "status": "draft",
                "prerequisite_codes": "NOPE-404",
            }, "demo-admin")

    def test_csv_formula_with_leading_space_neutralised(self):
        self.assertTrue(reports._csv_safe(" =cmd").startswith("'"))
        self.assertEqual(reports._csv_safe("plain text"), "plain text")


class JobRecoveryTests(IsolatedV6Db):
    def _backdate(self, job_id):
        with connection() as conn:
            conn.execute(
                "UPDATE jobs SET locked_at='2000-01-01T00:00:00+00:00' WHERE id=?",
                (job_id,))

    def test_stale_running_job_is_reclaimed(self):
        job_id = jobs.enqueue("notification_sweep", actor="demo-admin")
        claimed = jobs.claim("worker-1")
        self.assertEqual([item["id"] for item in claimed], [job_id])
        self._backdate(job_id)
        reclaimed = jobs.claim("worker-2", stale_after_seconds=1)
        self.assertEqual([item["id"] for item in reclaimed], [job_id])
        self.assertEqual(reclaimed[0]["attempts"], 2)
        self.assertEqual(reclaimed[0]["locked_by"], "worker-2")

    def test_stale_job_exhausting_attempts_fails(self):
        job_id = jobs.enqueue("outbox_delivery", actor="demo-admin", max_attempts=1)
        jobs.claim("worker-1")
        self._backdate(job_id)
        self.assertEqual(jobs.reclaim_stale(stale_after_seconds=1), 1)
        self.assertEqual(jobs.get_job(job_id)["status"], "failed")

    def test_worker_fencing(self):
        job_id = jobs.enqueue("notification_sweep", actor="demo-admin")
        jobs.claim("worker-1")
        self.assertFalse(jobs.complete(job_id, {}, worker_id="worker-2"))
        self.assertTrue(jobs.complete(job_id, {}, worker_id="worker-1"))


class NotificationClaimTests(IsolatedV6Db):
    def setUp(self):
        super().setUp()
        with connection() as conn:
            conn.execute("DELETE FROM notifications")

    def queue_one(self):
        with connection() as conn:
            return notifications.queue(
                conn, "E1003", "assignment_created",
                {"first_name": "Meera", "course_title": "Security Basics",
                 "course_code": "SEC-101", "due_date": "2026-12-01"},
                entity_type="assignment", entity_id=f"claim-test:{id(self)}")

    def test_permanent_failure_dead_letters_immediately(self):
        self.queue_one()

        def permanent(item):
            raise email.PermanentDeliveryFailure("Recipient has no work email")

        self.assertEqual(notifications.deliver(permanent), 0)
        with connection() as conn:
            status = conn.execute(
                "SELECT status, attempts FROM notifications "
                "ORDER BY id DESC LIMIT 1").fetchone()
            delivery = conn.execute(
                "SELECT status FROM notification_deliveries "
                "ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual((status["status"], status["attempts"]), ("dead", 1))
        self.assertEqual(delivery["status"], "dead")

    def test_claim_is_exclusive_and_stale_claim_reclaimed(self):
        notification_id = self.queue_one()
        first = notifications._claim_due(10, notifications._now())
        self.assertIn(notification_id, [item["id"] for item in first])
        self.assertEqual(notifications._claim_due(10, notifications._now()), [])
        with connection() as conn:
            conn.execute(
                "UPDATE notifications SET claimed_at='2000-01-01T00:00:00+00:00' "
                "WHERE id=?", (notification_id,))
        self.assertEqual(notifications.deliver(lambda item: None), 1)
        with connection() as conn:
            status = conn.execute(
                "SELECT status FROM notifications WHERE id=?",
                (notification_id,)).fetchone()[0]
        self.assertEqual(status, "sent")


class IdentityHardeningTests(IsolatedV6Db):
    def enable_proxy(self):
        os.environ.update({
            "LMS_AUTH_MODE": "proxy",
            "LMS_PROXY_SECRET": PROXY_SECRET,
            "LMS_PROXY_ROLE_GROUPS": "admins=learning_admin",
            "LMS_TRUSTED_PROXIES": "127.0.0.1/32",
        })
        config.reset_settings()
        identity.reset_nonce_cache()

    def assertion(self):
        import time
        now = int(time.time())
        return identity.sign_assertion({
            "sub": "E1003", "groups": ["admins"], "iat": now,
            "exp": now + 300, "nonce": "persist-test-123456",
        }, PROXY_SECRET)

    def test_nonce_survives_in_memory_reset(self):
        self.enable_proxy()
        token = self.assertion()
        identity.verify_header(token, remote="127.0.0.1")
        identity._seen_nonces.clear()  # simulate a process restart
        with self.assertRaises(identity.ProxyIdentityError):
            identity.verify_header(token, remote="127.0.0.1")

    def test_config_rejects_short_secrets_and_bad_cidrs(self):
        with self.assertRaises(ValueError):
            config.load_settings({"LMS_SESSION_SECRET": "short"})
        with self.assertRaises(ValueError):
            config.load_settings({
                "LMS_AUTH_MODE": "proxy", "LMS_PROXY_SECRET": "short"})
        with self.assertRaises(ValueError):
            config.load_settings({
                "LMS_AUTH_MODE": "proxy", "LMS_PROXY_SECRET": PROXY_SECRET,
                "LMS_TRUSTED_PROXIES": "not-a-cidr"})

    def test_demo_session_fails_closed_without_remote(self):
        body = {"role": "learner", "actor": "E1003"}
        missing = api.handle("POST", "/api/v1/session", {}, body, None, remote="")
        self.assertEqual(missing.status, 403)
        unknown = api.handle("POST", "/api/v1/session", {},
                             {"role": "learner", "actor": "NOPE"}, None,
                             remote="127.0.0.1")
        self.assertEqual(unknown.status, 400)
        local = api.handle("POST", "/api/v1/session", {}, body, None,
                           remote="127.0.0.1")
        self.assertEqual(local.status, 200)


class HashChainTests(IsolatedV6Db):
    def test_chain_verifies(self):
        result = audit_chain.verify_chain()
        self.assertTrue(result["valid"], result)
        self.assertGreater(result["entries"], 0)
        self.assertEqual(result["legacy_unverified"], 0)

    def test_tamper_breaks_chain(self):
        with connection() as conn:
            target = conn.execute(
                "SELECT id FROM audit_events ORDER BY id LIMIT 1").fetchone()[0]
            conn.execute(
                "UPDATE audit_events SET details_json='{\"tampered\":true}' "
                "WHERE id=?", (target,))
        result = audit_chain.verify_chain()
        self.assertFalse(result["valid"])
        self.assertEqual(result["broken_at"], target)

    def test_audit_export_permissions(self):
        allowed = self.call("GET", "/audit/export?limit=5", role="auditor")
        self.assertEqual(allowed.status, 200)
        self.assertTrue(allowed.payload["verification"]["valid"])
        self.assertTrue(allowed.payload["items"][0]["entry_hash"])
        self.assertEqual(self.call("GET", "/audit/export", role="learner",
                                   actor="E1003").status, 403)
        verify = self.call("GET", "/audit/verify", role="auditor")
        self.assertEqual(verify.status, 200)
        self.assertTrue(verify.payload["valid"])


class SkillsTests(IsolatedV6Db):
    def test_taxonomy_and_mapping(self):
        created = skills.create_skill({
            "code": "data-care", "name": "Data care", "category": "Compliance",
        }, "demo-admin")
        self.assertEqual(created["code"], "DATA-CARE")
        skills.map_course_skill("SEC-101", {
            "skill_code": "DATA-CARE", "target_level": 2}, "demo-admin")
        mapped = skills.course_skills("SEC-101")
        self.assertIn("DATA-CARE", [item["skill_code"] for item in mapped])
        with self.assertRaises(ValueError):
            skills.map_course_skill("SEC-101", {
                "skill_code": "DATA-CARE", "target_level": 9}, "demo-admin")
        with self.assertRaises(ValueError):
            skills.create_skill({"code": "Bad"}, "demo-admin")

    def test_completion_awards_skill_level(self):
        services.complete_assignment("E1003", "ETH-101", 85, "E1003")
        profile = {item["skill_code"]: item
                   for item in skills.employee_profile("E1003")}
        self.assertEqual(profile["ETHICS"]["level"], 2)
        self.assertEqual(profile["ETHICS"]["source"], "course_completion")
        self.assertEqual(profile["ETHICS"]["evidence"], "ETH-101")

    def test_completion_never_downgrades_assessed_level(self):
        skills.set_employee_skill("E1003", {
            "skill_code": "SEC-AWARENESS", "level": 5,
            "evidence": "Annual assessment"}, "E1004", source="assessment")
        services.complete_assignment("E1003", "SEC-101", 90, "E1003")
        profile = {item["skill_code"]: item
                   for item in skills.employee_profile("E1003")}
        self.assertEqual(profile["SEC-AWARENESS"]["level"], 5)
        self.assertEqual(profile["SEC-AWARENESS"]["source"], "assessment")

    def test_gap_analysis_and_recommendations(self):
        before = skills.gap_analysis("E1003")
        self.assertGreaterEqual(before["summary"]["skills_tracked"], 3)
        ethics = next(item for item in before["skills"]
                      if item["skill_code"] == "ETHICS")
        self.assertEqual(ethics["status"], "gap")
        self.assertIn("ETH-101",
                      [c["course_code"] for c in ethics["recommended_courses"]])
        skills.set_employee_skill("E1003", {
            "skill_code": "ETHICS", "level": 2}, "demo-admin")
        after = skills.gap_analysis("E1003")
        ethics_after = next(item for item in after["skills"]
                            if item["skill_code"] == "ETHICS")
        self.assertEqual(ethics_after["status"], "met")
        self.assertGreater(after["summary"]["coverage_percent"], 0)

    def test_skills_api_permissions(self):
        self.assertEqual(self.call("POST", "/skills", {
            "code": "NEW-1", "name": "New"}, role="learner", actor="E1003").status, 403)
        self.assertEqual(self.call("POST", "/skills", {
            "code": "NEW-1", "name": "New"}).status, 201)
        profile = self.call("GET", "/employees/E1003/skills",
                            role="manager", actor="E1002")
        self.assertEqual(profile.status, 200)
        self.assertIn("gaps", profile.payload)
        self.assertEqual(self.call("GET", "/employees/E1003/skills",
                                   role="learner", actor="E1001").status, 403)
        self.assertEqual(self.call("GET", "/employees/NOPE/skills").status, 404)

    def test_team_gaps_scoping(self):
        learner = self.call("GET", "/skills/team-gaps", role="learner", actor="E1003")
        self.assertEqual(learner.payload["employee_count"], 1)
        manager = self.call("GET", "/skills/team-gaps", role="manager", actor="E1002")
        self.assertGreaterEqual(manager.payload["employee_count"], 3)
        self.assertTrue(manager.payload["gaps"])


class MasteryReviewTests(IsolatedV6Db):
    def test_pass_schedules_review_and_ladder(self):
        quiz_id = self.quiz_lesson("SEC-101")
        result = content.submit_quiz("E1003", quiz_id, [1, 1, 1], actor="E1003")
        self.assertTrue(result["passed"])
        row = self.review_row("E1003", quiz_id)
        self.assertEqual((row["repetitions"], row["interval_days"]), (1, 3))
        self.assertEqual(content.list_review_queue("E1003"), [])
        with connection() as conn:
            conn.execute(
                "UPDATE review_schedules SET due_at='2000-01-01T00:00:00+00:00' "
                "WHERE employee_id='E1003' AND lesson_id=?", (quiz_id,))
        queue = content.list_review_queue("E1003")
        self.assertEqual([item["lesson_id"] for item in queue], [quiz_id])
        content.submit_quiz("E1003", quiz_id, [1, 1, 1], actor="E1003")
        row = self.review_row("E1003", quiz_id)
        self.assertEqual((row["repetitions"], row["interval_days"]), (2, 7))

    def test_fail_resets_review_schedule(self):
        quiz_id = self.quiz_lesson("SEC-101")
        content.submit_quiz("E1003", quiz_id, [1, 1, 1], actor="E1003")
        content.submit_quiz("E1003", quiz_id, [0, 0, 0], actor="E1003")
        row = self.review_row("E1003", quiz_id)
        self.assertEqual((row["repetitions"], row["interval_days"]), (0, 1))

    def test_review_queue_api_scoping(self):
        quiz_id = self.quiz_lesson("SEC-101")
        content.submit_quiz("E1003", quiz_id, [1, 1, 1], actor="E1003")
        mine = self.call("GET", "/review-queue", role="learner", actor="E1003")
        self.assertEqual(mine.status, 200)
        self.assertEqual(mine.payload["count"], 0)  # not due for 3 days
        self.assertEqual(self.call("GET", "/review-queue?employee_id=E1003",
                                   role="learner", actor="E1001").status, 403)


class AccessibilityGateTests(IsolatedV6Db):
    def _draft_with_youtube(self):
        content.create_course({
            "course_code": "A11Y-1", "title": "Accessible?", "status": "draft",
        }, "E1004")
        module = content.create_module("A11Y-1", {"title": "M"}, "E1004")
        return content.create_lesson(module["id"], {
            "title": "Watch", "lesson_type": "youtube",
            "content": "https://youtu.be/aqz-KE-bpKQ",
        }, "E1004")

    def test_publish_blocked_without_transcript(self):
        lesson = self._draft_with_youtube()
        report = content.accessibility_report("A11Y-1")
        self.assertFalse(report["publishable"])
        self.assertEqual(report["errors"][0]["lesson_id"], lesson["id"])
        with self.assertRaises(ValueError):
            content.update_course("A11Y-1", {"status": "published"}, "E1004")
        content.update_lesson(lesson["id"],
                              {"transcript": "Spoken text of the video."}, "E1004")
        self.assertTrue(content.accessibility_report("A11Y-1")["publishable"])
        patched = content.update_course("A11Y-1", {"status": "published"}, "E1004")
        self.assertEqual(patched["status"], "published")

    def test_accessibility_endpoint_permissions(self):
        self._draft_with_youtube()
        self.assertEqual(self.call("GET", "/courses/A11Y-1/accessibility",
                                   role="instructor", actor="E1004").status, 200)
        self.assertEqual(self.call("GET", "/courses/A11Y-1/accessibility",
                                   role="learner", actor="E1003").status, 403)
        self.assertEqual(self.call("GET", "/courses/NOPE/accessibility").status, 404)

    def test_seeded_courses_pass_gate(self):
        for code in ("SEC-101", "ETH-101", "ENG-201", "MGR-101"):
            report = content.accessibility_report(code)
            self.assertEqual(report["errors"], [], code)


if __name__ == "__main__":
    unittest.main()
