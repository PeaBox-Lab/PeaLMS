"""v0.9.0 tests: SCIM 2.0 users, package media embedding + update-import,
and background-sync static wiring."""

import base64
import copy
import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from lms import api, apikeys, config, content, media, packages, services
from lms.db import SCHEMA_VERSION, connection, init_db, schema_version
from lms.seed import seed

SECRET = "test-secret-not-for-production-0123456789"
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"0" * 64

MANAGED_ENV = (
    "LMS_DB_PATH", "LMS_DATA_DIR", "LMS_MEDIA_DIR", "LMS_DEMO_MODE",
    "LMS_RATE_LIMIT_PER_MINUTE", "LMS_SESSION_SECRET", "LMS_SEED_ON_START",
    "LMS_HOST", "LMS_PORT", "LMS_MEDIA_SIGNING_SECRET", "LMS_AUTH_MODE",
)


class IsolatedV9Db(unittest.TestCase):
    def setUp(self):
        self._saved = {key: os.environ.get(key) for key in MANAGED_ENV}
        self.tmp = Path(tempfile.mkdtemp(prefix="lms-v9-"))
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

    def call(self, method, path, body=None, role="platform_admin", actor="demo-admin",
             identity=None):
        parsed = urlparse(path)
        query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        return api.handle(
            method, "/api/v1" + parsed.path, query, body or {},
            identity or {"role": role, "actor": actor},
        )


class SchemaTests(IsolatedV9Db):
    def test_meta_reports_v9(self):
        self.assertEqual(schema_version(), SCHEMA_VERSION)
        self.assertEqual(self.call("GET", "/meta").payload["version"], "0.9.0")


class ScimTests(IsolatedV9Db):
    def new_user(self):
        return {
            "userName": "new.person", "externalId": "E2001",
            "name": {"givenName": "New", "familyName": "Person"},
            "emails": [{"value": "new.person@example.com", "primary": True}],
            "department": "Engineering", "title": "Engineer",
            "manager": {"value": "E1002"}, "active": True,
        }

    def test_create_get_and_list(self):
        created = self.call("POST", "/scim/v2/Users", self.new_user())
        self.assertEqual(created.status, 201)
        self.assertEqual(created.payload["id"], "E2001")
        self.assertIn("/scim/v2/Users/E2001", created.headers.get("Location", ""))
        self.assertEqual(created.payload["manager"]["display"], "Vikram Singh")
        self.assertEqual(created.payload["emails"][0]["value"],
                         "new.person@example.com")
        fetched = self.call("GET", "/scim/v2/Users/E2001")
        self.assertEqual(fetched.status, 200)
        self.assertEqual(fetched.payload["userName"], "new.person")
        listed = self.call("GET", "/scim/v2/Users?filter=userName%20eq%20%22new.person%22")
        self.assertEqual(listed.payload["totalResults"], 1)
        self.assertIn("ListResponse", listed.payload["schemas"][0])
        paged = self.call("GET", "/scim/v2/Users?startIndex=2&count=2")
        self.assertEqual(paged.payload["itemsPerPage"], 2)
        self.assertEqual(paged.payload["startIndex"], 2)
        self.assertGreater(paged.payload["totalResults"], 2)

    def test_duplicate_and_missing(self):
        self.assertEqual(self.call("POST", "/scim/v2/Users", self.new_user()).status, 201)
        duplicate = self.call("POST", "/scim/v2/Users", self.new_user())
        self.assertEqual(duplicate.status, 409)
        self.assertEqual(duplicate.payload["status"], "409")
        missing = self.call("GET", "/scim/v2/Users/NOPE-1")
        self.assertEqual(missing.status, 404)
        self.assertEqual(missing.payload["detail"], "User NOPE-1 not found")

    def test_put_patch_delete_lifecycle(self):
        self.call("POST", "/scim/v2/Users", self.new_user())
        replaced = self.call("PUT", "/scim/v2/Users/E2001", {
            "userName": "new.person", "department": "People",
            "name": {"givenName": "New", "familyName": "Person"},
        })
        self.assertEqual(replaced.payload["department"], "People")
        self.assertEqual(replaced.payload["title"], "Engineer")  # preserved
        patched = self.call("PATCH", "/scim/v2/Users/E2001", {
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
            "Operations": [
                {"op": "replace", "path": "active", "value": False},
                {"op": "add", "path": "department", "value": "Learning"},
            ],
        })
        self.assertEqual(patched.status, 200)
        self.assertFalse(patched.payload["active"])
        self.assertEqual(patched.payload["department"], "Learning")
        bad_patch = self.call("PATCH", "/scim/v2/Users/E2001", {
            "Operations": [{"op": "replace", "path": "nonsense", "value": 1}],
        })
        self.assertEqual(bad_patch.status, 400)
        deleted = self.call("DELETE", "/scim/v2/Users/E2001", {})
        self.assertEqual(deleted.status, 204)
        employee = services.get_employee("E2001")
        self.assertEqual(employee["employment_status"], "inactive")
        self.assertEqual({r["role"] for r in employee["roles"]}, {"learner"})

    def test_search_and_filter_errors(self):
        self.call("POST", "/scim/v2/Users", self.new_user())
        searched = self.call("POST", "/scim/v2/Users/.search", {
            "schemas": ["urn:ietf:params:scim:protocol:2.0:SearchRequest"],
            "filter": 'department eq "Engineering"', "startIndex": 1, "count": 100,
        })
        self.assertEqual(searched.status, 200)
        ids = [item["id"] for item in searched.payload["Resources"]]
        self.assertIn("E2001", ids)
        bad = self.call("GET", "/scim/v2/Users?filter=bogusattr%20eq%20%22x%22")
        self.assertEqual(bad.status, 400)

    def test_scim_permissions_and_service_key(self):
        self.assertEqual(self.call(
            "GET", "/scim/v2/Users", role="learner", actor="E1003").status, 403)
        key = apikeys.create_key({"name": "IdP sync", "role": "platform_admin"},
                                 "demo-admin")
        identity = apikeys.verify_key(key["api_key"])
        listed = self.call("GET", "/scim/v2/Users", identity=identity)
        self.assertEqual(listed.status, 200)
        self.assertGreater(listed.payload["totalResults"], 0)


class PackageMediaTests(IsolatedV9Db):
    def _course_with_video(self, code="EMB-1"):
        content.create_course({
            "course_code": code, "title": "Media course", "status": "draft",
        }, "E1004")
        module = content.create_module(code, {"title": "M"}, "E1004")
        uploaded = media.store("clip.mp4", "video/mp4", MP4, "E1004")
        lesson = content.create_lesson(module["id"], {
            "title": "Watch", "lesson_type": "video", "media_id": uploaded["id"],
            "transcript": "Spoken words.",
        }, "E1004")
        return uploaded, lesson

    def test_embedded_media_roundtrip(self):
        uploaded, _lesson = self._course_with_video()
        pack = packages.export_course("EMB-1", "E1004")
        self.assertTrue(packages.verify_pack(pack)["valid"])
        ref = pack["manifest"]["modules"][0]["lessons"][0]["media_ref"]
        self.assertIn("content_base64", ref)
        raw = base64.b64decode(ref["content_base64"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(), ref["checksum"])
        # Simulate a fresh instance: the original file is gone.
        with connection() as conn:
            conn.execute("UPDATE lessons SET media_id=NULL WHERE media_id=?",
                         (uploaded["id"],))
            conn.execute("DELETE FROM media WHERE id=?", (uploaded["id"],))
        manifest = copy.deepcopy(pack["manifest"])
        manifest["course"]["course_code"] = "EMB-2"
        imported = packages.import_package(manifest, "E1004")
        self.assertFalse(imported["deduplicated"])
        detail = content.get_course_detail("EMB-2", actor="E1004",
                                           include_unpublished=True)
        lesson = detail["modules"][0]["lessons"][0]
        self.assertTrue(lesson["stream_url"].startswith("/media/"))
        with connection() as conn:
            restored = conn.execute(
                "SELECT checksum FROM media WHERE id=?",
                (lesson["media_id"],)).fetchone()
        self.assertEqual(restored["checksum"], ref["checksum"])

    def test_corrupt_embedded_media_rejected(self):
        uploaded, _lesson = self._course_with_video("EMB-9")
        pack = packages.export_course("EMB-9", "E1004")
        manifest = copy.deepcopy(pack["manifest"])
        manifest["course"]["course_code"] = "EMB-10"
        manifest["modules"][0]["lessons"][0]["media_ref"]["content_base64"] = \
            base64.b64encode(b"not the right bytes at all........").decode()
        # With the original file present locally the checksum ref resolves
        # legitimately; remove it so the embedded bytes are authoritative.
        with connection() as conn:
            conn.execute("UPDATE lessons SET media_id=NULL WHERE media_id=?",
                         (uploaded["id"],))
            conn.execute("DELETE FROM media WHERE id=?", (uploaded["id"],))
        with self.assertRaises(ValueError):
            packages.import_package(manifest, "E1004")


class PackageUpdateTests(IsolatedV9Db):
    def _course_v1(self):
        content.create_course({
            "course_code": "UPD-1", "title": "Original", "status": "draft",
            "version": "1.0",
        }, "E1004")
        module = content.create_module("UPD-1", {"title": "M"}, "E1004")
        content.create_lesson(module["id"], {
            "title": "Original lesson", "lesson_type": "text",
            "content": "Version one body.",
        }, "E1004")
        content.update_course("UPD-1", {"status": "published"}, "E1004")

    def _manifest(self, version, title, lesson_title):
        pack = packages.export_course("UPD-1", "E1004")
        manifest = copy.deepcopy(pack["manifest"])
        manifest["course"]["version"] = version
        manifest["course"]["title"] = title
        manifest["modules"][0]["lessons"][0]["title"] = lesson_title
        return manifest

    def test_update_replaces_curriculum_and_drafts(self):
        self._course_v1()
        manifest = self._manifest("2.0", "Replacement", "New lesson")
        result = packages.import_package(manifest, "E1004", mode="update")
        self.assertEqual(result["mode"], "update")
        detail = content.get_course_detail("UPD-1", actor="E1004",
                                           include_unpublished=True)
        self.assertEqual(detail["version"], "2.0")
        self.assertEqual(detail["status"], "draft")
        self.assertEqual(detail["title"], "Replacement")
        self.assertEqual(detail["modules"][0]["lessons"][0]["title"], "New lesson")
        # Retrying the identical pack file is deduplicated before the
        # version check (a fresh export would embed a new timestamp).
        again = packages.import_package(manifest, "E1004", mode="update")
        self.assertTrue(again["deduplicated"])

    def test_update_requires_newer_version_and_existing_course(self):
        self._course_v1()
        with self.assertRaises(ValueError):
            packages.import_package(
                self._manifest("1.0", "Same version", "Nope"), "E1004",
                mode="update")
        manifest = self._manifest("3.0", "Ghost", "Nope")
        manifest["course"]["course_code"] = "GHOST-1"
        with self.assertRaises(ValueError):
            packages.import_package(manifest, "E1004", mode="update")

    def test_update_via_api(self):
        self._course_v1()
        response = self.call("POST", "/packages/import", {
            "package": self._manifest("2.5", "Via API", "API lesson"),
            "mode": "update",
        }, role="instructor", actor="E1004")
        self.assertEqual(response.status, 201)
        self.assertEqual(response.payload["course"]["title"], "Via API")


class BackgroundSyncStaticTests(IsolatedV9Db):
    def test_service_worker_and_queue_wiring_present(self):
        root = Path(__file__).resolve().parent.parent / "lms" / "static"
        worker = (root / "sw.js").read_text(encoding="utf-8")
        app = (root / "app.js").read_text(encoding="utf-8")
        self.assertIn("pealms-sync", worker)
        self.assertIn("flush-sync", worker)
        self.assertIn("pealms-sync", app)
        self.assertIn("flushSyncQueue", app)


if __name__ == "__main__":
    unittest.main()
