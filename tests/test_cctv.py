"""Focused CCTV route and secret-storage tests; no MySQL service is required."""

import importlib.util
import unittest
from unittest.mock import patch

import auth_helpers
import app.routes.cctv as cctv_routes
from run import create_app


class CctvModuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app("default")
        cls.app.config.update(TESTING=True, CCTV_ENCRYPTION_KEY="")

    def setUp(self):
        self.app.config["CCTV_ENCRYPTION_KEY"] = ""
        self.client = self.app.test_client()
        self.user_patch = patch.object(auth_helpers, "get_current_user", return_value={
            "id": "test-user", "role": "MANAGER", "full_name": "Test Manager"
        })
        self.user_patch.start()
        self.addCleanup(self.user_patch.stop)
        self.module_user_patch = patch.object(cctv_routes, "get_current_user", return_value={
            "id": "test-user", "role": "MANAGER", "full_name": "Test Manager"
        })
        self.module_user_patch.start()
        self.addCleanup(self.module_user_patch.stop)

    def test_dashboard_reports_not_configured_without_video_or_status_probe(self):
        with patch.object(cctv_routes, "query_one", return_value={"total": 0}), \
             patch.object(cctv_routes, "query_all", return_value=[]) as query_all:
            response = self.client.get("/cctv/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"NOT CONFIGURED", response.data)
        self.assertIn(b"no live video is available", response.data.lower())
        self.assertNotIn(b"<video", response.data.lower())
        self.assertEqual(query_all.call_count, 2)

    def test_non_owner_manager_is_denied(self):
        tenant = {"id": "tenant-user", "role": "TENANT", "full_name": "Test Tenant"}
        with patch.object(auth_helpers, "get_current_user", return_value=tenant), \
             patch.object(cctv_routes, "get_current_user", return_value=tenant), \
             patch.object(cctv_routes, "query_one") as query_one:
            response = self.client.get("/cctv/cameras")
        self.assertEqual(response.status_code, 403)
        query_one.assert_not_called()

    def test_camera_edit_query_does_not_select_connection_secrets(self):
        camera = {"id": "camera-1", "name": "Entrance", "floor": "Ground",
                  "location": None, "group_id": None, "recorder_id": None,
                  "channel_number": None, "manufacturer": None, "model": None, "notes": None}
        with patch.object(cctv_routes, "query_one", return_value=camera) as query_one, \
             patch.object(cctv_routes, "query_all", return_value=[]):
            response = self.client.get("/cctv/cameras/camera-1/edit")
        self.assertEqual(response.status_code, 200)
        query = query_one.call_args.args[0].lower()
        self.assertNotIn("ciphertext", query)
        self.assertNotIn("connection_url", query)
        self.assertNotIn("connection_password", query)
        self.assertNotIn(b"rtsp://", response.data.lower())

    def test_stream_route_is_not_available(self):
        response = self.client.get("/cctv/cameras/camera-1/stream")
        self.assertEqual(response.status_code, 404)

    @unittest.skipUnless(importlib.util.find_spec("cryptography"), "cryptography dependency is not installed")
    def test_camera_registration_encrypts_connection_fields_and_audits_metadata_only(self):
        from cryptography.fernet import Fernet

        self.app.config["CCTV_ENCRYPTION_KEY"] = Fernet.generate_key().decode("ascii")
        secrets = ("rtsp://camera-user:camera-password@10.0.0.8/live", "camera-user", "camera-password")
        with patch.object(cctv_routes, "query_one", return_value=None), \
             patch.object(cctv_routes, "execute") as execute, \
             patch.object(cctv_routes, "audit") as audit:
            response = self.client.post("/cctv/cameras/add", data={
                "name": "North entrance", "floor": "Ground floor",
                "connection_url": secrets[0], "connection_username": secrets[1],
                "connection_password": secrets[2],
            })
        self.assertEqual(response.status_code, 302)
        values = execute.call_args.args[1]
        encrypted_values = values[9:12]
        for secret, ciphertext in zip(secrets, encrypted_values):
            self.assertNotEqual(secret.encode(), ciphertext)
            self.assertNotIn(secret, audit.call_args.kwargs["new"])
        self.assertEqual(audit.call_args.args[:2], ("CAMERA_REGISTERED", "CCTV"))

    @unittest.skipUnless(importlib.util.find_spec("cryptography"), "cryptography dependency is not installed")
    def test_cctv_secret_is_encrypted_at_rest(self):
        from cryptography.fernet import Fernet
        from app.cctv_security import decrypt_cctv_secret, encrypt_cctv_secret

        self.app.config["CCTV_ENCRYPTION_KEY"] = Fernet.generate_key().decode("ascii")
        plaintext = "rtsp://user:password@camera.local/live"
        with self.app.app_context():
            encrypted = encrypt_cctv_secret(plaintext)
            self.assertNotIn(plaintext.encode(), encrypted)
            self.assertEqual(decrypt_cctv_secret(encrypted), plaintext)

    def test_secrets_cannot_be_saved_without_encryption_key(self):
        from app.cctv_security import encrypt_cctv_secret

        with self.app.app_context(), self.assertRaises(RuntimeError):
            encrypt_cctv_secret("private-value")


if __name__ == "__main__":
    unittest.main()
