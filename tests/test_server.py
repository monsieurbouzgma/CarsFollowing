import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp import CookieJar
from aiohttp.test_utils import TestClient, TestServer

import server


def sample_store():
    return {
        "vehicles": [
            {"id": "v-1", "model": "Workshop test car", "identifier": "TEST-001", "vin": ""}
        ],
        "cases": [
            {
                "id": "c-1048",
                "number": 1048,
                "vehicleId": "v-1",
                "status": "open",
                "faultCodes": [],
                "tasks": [],
            }
        ],
    }


class BindAddressTests(unittest.TestCase):
    def test_configured_bind_rejects_non_lan_and_wildcard_addresses(self):
        for configured in ("0.0.0.0", "8.8.8.8", "169.254.1.1", "::1"):
            with self.subTest(configured=configured), patch.dict(
                os.environ, {"GARAGE_HOST": configured}
            ):
                with self.assertRaises(SystemExit):
                    server.select_bind_address([])


class SharedStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "garage.sqlite3"
        server.initialize_database(self.database)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_revision_check_preserves_latest_snapshot(self):
        first = sample_store()
        committed = server.commit_state(self.database, first, expected_revision=0)
        self.assertTrue(committed["ok"])
        self.assertEqual(committed["revision"], 1)

        stale = sample_store()
        stale["cases"][0]["notes"] = "Outdated write"
        rejected = server.commit_state(self.database, stale, expected_revision=0)

        self.assertTrue(rejected["conflict"])
        self.assertEqual(rejected["revision"], 1)
        self.assertEqual(server.read_state(self.database)["data"], first)
        server.initialize_database(self.database)
        self.assertEqual(server.read_state(self.database)["data"], first)

    def test_duplicate_vehicle_identifier_is_rejected(self):
        data = sample_store()
        data["vehicles"].append(
            {"id": "v-2", "model": "Duplicate", "identifier": "test 001", "vin": ""}
        )

        result = server.commit_state(self.database, data, expected_revision=0)

        self.assertFalse(result["ok"])
        self.assertIn("already exists", result["error"])
        self.assertEqual(server.read_state(self.database)["revision"], 0)


class WebSocketSyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "garage.sqlite3"
        server.initialize_database(self.database)
        self.app = server.make_app(self.database, "test-password-123")
        self.clients = []

    async def asyncTearDown(self):
        for client in self.clients:
            await client.close()
        self.temporary_directory.cleanup()

    async def create_authenticated_client(self):
        client = TestClient(
            TestServer(self.app),
            cookie_jar=CookieJar(unsafe=True),
        )
        await client.start_server()
        self.clients.append(client)
        response = await client.post(
            "/login",
            data={"password": "test-password-123"},
            allow_redirects=False,
        )
        self.assertEqual(response.status, 302)
        response.release()
        return client

    async def test_login_protects_app_and_updates_broadcast_live(self):
        unauthenticated = TestClient(
            TestServer(self.app),
            cookie_jar=CookieJar(unsafe=True),
        )
        await unauthenticated.start_server()
        self.clients.append(unauthenticated)
        denied = await unauthenticated.get("/", allow_redirects=False)
        self.assertEqual(denied.status, 302)
        denied.release()

        first_client = await self.create_authenticated_client()
        home = await first_client.get("/")
        self.assertEqual(home.status, 200)
        self.assertIn("Garage Case Record", await home.text())
        home.release()
        private_file = await first_client.get("/server.py")
        self.assertEqual(private_file.status, 404)
        private_file.release()
        first_socket = await first_client.ws_connect("/ws")
        self.assertEqual(
            await first_socket.receive_json(),
            {"type": "snapshot", "revision": 0, "data": None},
        )
        await first_socket.send_json({"type": "initialize", "data": sample_store()})
        initialized = await first_socket.receive_json()
        self.assertEqual(initialized["type"], "saved")
        self.assertEqual(initialized["revision"], 1)

        second_client = await self.create_authenticated_client()
        second_socket = await second_client.ws_connect("/ws")
        initial = await second_socket.receive_json()
        self.assertEqual(initial["type"], "snapshot")
        self.assertEqual(initial["revision"], 1)

        updated = sample_store()
        updated["cases"][0]["notes"] = "Live update"
        await first_socket.send_json(
            {"type": "change", "baseRevision": 1, "data": updated}
        )

        saved = await first_socket.receive_json()
        broadcast = await second_socket.receive_json()
        self.assertEqual(saved, {"type": "saved", "revision": 2})
        self.assertEqual(broadcast["type"], "snapshot")
        self.assertEqual(broadcast["revision"], 2)
        self.assertEqual(broadcast["data"]["cases"][0]["notes"], "Live update")

        await first_socket.send_json(
            {"type": "change", "baseRevision": 1, "data": sample_store()}
        )
        conflict = await first_socket.receive_json()
        self.assertEqual(conflict["type"], "conflict")
        self.assertEqual(conflict["revision"], 2)
        self.assertEqual(conflict["data"]["cases"][0]["notes"], "Live update")

        await first_socket.close()
        await second_socket.close()


if __name__ == "__main__":
    unittest.main()
