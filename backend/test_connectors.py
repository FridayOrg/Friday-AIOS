"""Offline integration tests using isolated storage and simulated providers."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from .app import connectors as c, calendar_client, gmail_client, hubspot_client, fathom_client


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(c.config, "ROOT_DIR", Path(tmp.name)))
        self.enterContext(patch.object(c, "_records", {}))
        env = dict(CONNECTOR_STORAGE="local", CONNECTOR_ORIGIN="http://localhost:3000",
                   CONNECTOR_SECRET="test", CONNECTOR_ENCRYPTION_KEY=Fernet.generate_key().decode())
        for prefix in ["GOOGLE_WEB", "HUBSPOT", "FATHOM"]:
            env[prefix + "_CLIENT_ID"] = "app"
            env[prefix + "_CLIENT_SECRET"] = "private"
        self.enterContext(patch.dict(os.environ, env))
        self.enterContext(patch.dict(c._LEGACY, {p: "legacy" for p in c._SCOPES}))
        app = FastAPI()
        app.include_router(c.router)
        self.client = TestClient(app)
        self.post = self.enterContext(patch.object(c.httpx, "post"))
        self.get = self.enterContext(patch.object(c.httpx, "get"))
        self.get.return_value = self.response({})

    def response(self, data, status=200):
        return httpx.Response(status, json=data, request=httpx.Request("GET", "https://example.org"))

    def call(self, name, **body):
        return self.client.post("/integrations/" + name, json=body, headers={"X-Connector-Secret": "test"})

    def connect(self, name):
        self.post.return_value = self.response(dict(access_token="fake-access", refresh_token="fake-refresh",
                                                    scope=c._SCOPES[name], expires_in=3600))
        return self.call(name, action="finish", code="one-time")

    def test_all_flows(self):
        for name in c._SCOPES:
            with self.subTest(provider=name):
                self.assertEqual(self.call("status").json()[name]["status"], "Environment")
                url = self.call(name, action="start", state="nonce").json()["url"]
                query = parse_qs(urlsplit(url).query)
                self.assertEqual(query["state"], ["nonce"])
                self.assertEqual(query["redirect_uri"], ["http://localhost:3000/api/integrations/" + name])
                self.assertNotIn("private", url)
                self.assertEqual(self.connect(name).json(), {"ok": True})
                self.assertNotIn("fake", c._read(c._key(name)))
                c._records.clear()
                self.assertEqual(c.access(name), "fake-access")
                self.assertNotIn("fake", self.call("status").text)
                c.record(name)["expires"] = 0
                self.post.return_value = self.response(dict(access_token="new", refresh_token="rotated"))
                self.assertEqual(c.access(name), "new")
                c._records.clear()
                self.assertEqual(c.record(name)["refresh"], "rotated")
                self.assertEqual(self.call(name, action="disconnect").status_code, 200)
                c._records.clear()
                self.assertIsNone(c.access(name))

    def test_failure_keeps_existing_connection(self):
        self.assertEqual(self.client.post("/integrations/status", json={}).status_code, 403)
        self.assertEqual(self.call("unknown").status_code, 404)
        self.get.return_value = self.response({}, 403)
        self.assertEqual(self.connect("gmail").status_code, 502)
        self.assertEqual(c.access("gmail"), "legacy")

    def test_clients(self):
        for name in c._SCOPES:
            self.assertTrue(self.connect(name).is_success)
        for token in [gmail_client._access_token, gmail_client._send_access_token,
                      calendar_client._access_token, calendar_client._write_access_token]:
            self.assertEqual(token(), "fake-access")
        self.assertEqual(hubspot_client._headers()["Authorization"], "Bearer fake-access")
        self.get.reset_mock()
        self.get.side_effect = [self.response({"items": [{"recording_id": 12}]}),
                                self.response({"summary": {"markdown_formatted": "meeting text"}})]
        meetings = fathom_client.list_meetings()
        self.assertIn("meeting text", str(meetings))
        self.assertNotIn("include_summary", self.get.call_args_list[0].kwargs["params"])
        self.assertTrue(self.get.call_args.args[0].endswith("/recordings/12/summary"))
