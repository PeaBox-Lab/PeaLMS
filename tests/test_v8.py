"""v0.8.0 tests: service-account API keys, xAPI statements and auto-emission."""

import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from lms import api, apikeys, config, content, services, xapi
from lms.db import SCHEMA_VERSION, connection, init_db, schema_version
from lms.seed import seed
from lms.server import create_server

SECRET = "test-secret-not-for-production-0123456789"

MANAGED_ENV = (
    "LMS_DB_PATH", "LMS_DATA_DIR", "LMS_MEDIA_DIR", "LMS_DEMO_MODE",
    "LMS_RATE_LIMIT_PER_MINUTE", "LMS_SESSION_SECRET", "LMS_SEED_ON_START",
    "LMS_HOST", "LMS_PORT", "LMS_MEDIA_SIGNING_SECRET", "LMS_AUTH_MODE",
)


class IsolatedV8Db(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in MANAGED_ENV}
        self.tmp = Path(tempfile.mkdtemp(prefix="lms-v8-"))
        for key in ("LMS_AUTH_MODE", "LMS_MEDIA_SIGNING_SECRET"):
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


class SchemaTests(IsolatedV8Db):
    def test_schema_version_is_current(self):
        self.assertEqual(schema_version(), SCHEMA_VERSION)
        self.assertGreaterEqual(SCHEMA_VERSION, 9)

    def test_v8_tables_exist(self):
        with connection() as conn:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"api_keys", "xapi_statements"} <= tables)

    def test_meta_reports_v8(self):
        self.assertEqual(self.call("GET", "/meta").payload["version"], "0.8.0")


class ApiKeyTests(IsolatedV8Db):
    def test_create_verify_revoke(self):
        created = apikeys.create_key(
            {"name": "HRIS sync", "role": "learner"}, "demo-admin")
        token = created["api_key"]
        self.assertTrue(token)
        identity = apikeys.verify_key(token)
        self.assertEqual(identity["actor"], "svc:hris-sync")
        self.assertEqual(identity["role"], "learner")
        self.assertEqual(identity["source"], "api_key")
        listed = apikeys.list_keys()
        self.assertNotIn("api_key", listed[0])
        self.assertNotIn("key_hash", listed[0])
        self.assertNotIn(token, json.dumps(listed))
        apikeys.revoke_key(created["id"], "demo-admin")
        self.assertIsNone(apikeys.verify_key(token))

    def test_rotate_invalidates_old_token(self):
        created = apikeys.create_key({"name": "LRS bridge", "role": "auditor"},
                                     "demo-admin")
        rotated = apikeys.rotate_key(created["id"], "demo-admin")
        self.assertNotEqual(rotated["api_key"], created["api_key"])
        self.assertIsNone(apikeys.verify_key(created["api_key"]))
        self.assertEqual(apikeys.verify_key(rotated["api_key"])["actor"],
                         "svc:lrs-bridge")

    def test_expired_and_wrong_keys_rejected(self):
        created = apikeys.create_key(
            {"name": "Short lived", "role": "learner", "expires_days": 1},
            "demo-admin")
        with connection() as conn:
            conn.execute("UPDATE api_keys SET expires_at='2000-01-01T00:00:00+00:00' "
                         "WHERE id=?", (created["id"],))
        self.assertIsNone(apikeys.verify_key(created["api_key"]))
        self.assertIsNone(apikeys.verify_key("not-a-real-key"))
        with self.assertRaises(ValueError):
            apikeys.create_key({"name": "Bad", "role": "superuser"}, "demo-admin")
        with self.assertRaises(ValueError):
            apikeys.create_key({"name": "Bad", "role": "learner",
                                "expires_days": 0}, "demo-admin")

    def test_api_key_endpoints_permissions(self):
        self.assertEqual(self.call(
            "POST", "/api-keys", {"name": "X", "role": "learner"},
            role="learner", actor="E1003").status, 403)
        created = self.call("POST", "/api-keys",
                            {"name": "Reporting", "role": "auditor"})
        self.assertEqual(created.status, 201)
        self.assertIn("api_key", created.payload)
        listed = self.call("GET", "/api-keys")
        self.assertNotIn("api_key", json.dumps(listed.payload))
        revoked = self.call("POST", f"/api-keys/{created.payload['id']}/revoke", {})
        self.assertEqual(revoked.status, 200)
        self.assertIsNone(apikeys.verify_key(created.payload["api_key"]))


class HttpApiKeyTests(IsolatedV8Db):
    def setUp(self):
        super().setUp()
        self.server = create_server("127.0.0.1", 0, rate_limit_per_minute=0)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        super().tearDown()

    def _get_me(self, headers):
        request = urllib.request.Request(self.base + "/api/v1/me")
        for name, value in headers.items():
            request.add_header(name, value)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_api_key_authenticates_over_http(self):
        created = apikeys.create_key(
            {"name": "HTTP probe", "role": "auditor"}, "demo-admin")
        status, payload = self._get_me({"X-API-Key": created["api_key"]})
        self.assertEqual(status, 200)
        self.assertEqual(payload["session_role"], "auditor")
        self.assertEqual(payload["employee_id"], "svc:http-probe")
        status, _ = self._get_me({"X-API-Key": "bogus-token-value"})
        self.assertEqual(status, 401)
        apikeys.revoke_key(created["id"], "demo-admin")
        status, _ = self._get_me({"X-API-Key": created["api_key"]})
        self.assertEqual(status, 401)


class XapiTests(IsolatedV8Db):
    def test_normalize_and_dedupe(self):
        first = xapi.record_statement({
            "id": "stmt-0001",
            "actor": {"account": {"name": "E1003"}},
            "verb": {"id": "http://adlnet.gov/expapi/verbs/completed"},
            "object": {"id": "SEC-101", "objectType": "Activity"},
            "result": {"success": True},
        }, "E1003")
        self.assertTrue(first["stored"])
        again = xapi.record_statement({
            "id": "stmt-0001", "actor": "E1003", "verb": "completed",
            "object": "SEC-101",
        }, "E1003")
        self.assertTrue(again["deduplicated"])
        listed = xapi.list_statements(actor="E1003", verb="completed")
        self.assertEqual(listed["total"], 1)
        item = listed["items"][0]
        self.assertEqual(item["verb_short"], "completed")
        self.assertEqual(item["result"], {"success": True})

    def test_completion_emits_statement(self):
        services.complete_assignment("E1003", "SEC-101", 90, "E1003")
        listed = xapi.list_statements(actor="E1003", verb="completed",
                                      object_id="SEC-101")
        self.assertGreaterEqual(listed["total"], 1)

    def test_quiz_attempt_emits_statement(self):
        content.submit_quiz("E1003", self.quiz_lesson(), [1, 1, 1], actor="E1003")
        listed = xapi.list_statements(actor="E1003", verb="passed")
        self.assertGreaterEqual(listed["total"], 1)

    def test_xapi_api_scoping(self):
        own = self.call("POST", "/xapi/statements", {
            "actor": "E1003", "verb": "completed", "object": "ETH-101",
        }, role="learner", actor="E1003")
        self.assertEqual(own.status, 201)
        other = self.call("POST", "/xapi/statements", {
            "actor": "E1002", "verb": "completed", "object": "ETH-101",
        }, role="learner", actor="E1003")
        self.assertEqual(other.status, 400)
        self.assertIn("only record statements for yourself", other.payload["error"])
        mine = self.call("GET", "/xapi/statements", role="learner", actor="E1003")
        self.assertTrue(all(item["actor"] == "E1003" for item in mine.payload["items"]))
        auditor = self.call("GET", "/xapi/statements?actor=E1002", role="auditor")
        self.assertEqual(auditor.status, 200)

    def test_batch_recording(self):
        result = self.call("POST", "/xapi/statements", {"statements": [
            {"actor": "E1003", "verb": "experienced", "object": "SEC-101"},
            {"actor": "E1003", "verb": "completed", "object": "SEC-101"},
        ]}, role="learner", actor="E1003")
        self.assertEqual(result.status, 201)
        self.assertEqual(len(result.payload["results"]), 2)
        self.assertTrue(all(item["stored"] for item in result.payload["results"]))


if __name__ == "__main__":
    unittest.main()
