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
        for prefix in ["GOOGLE_WEB", "HUBSPOT", "FATHOM", "MICROSOFT"]:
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
        self.graph = self.enterContext(patch.object(c.httpx, "request"))
        self.graph.return_value = self.response({"mail": "test@example.org"})

    def response(self, data, status=200):
        return httpx.Response(status, json=data, request=httpx.Request("GET", "https://example.org"))

    def call(self, name, **body):
        return self.client.post("/integrations/" + name, json=body, headers={"X-Connector-Secret": "test"})

    def connect(self, name):
        self.post.return_value = self.response(dict(access_token="fake-access", refresh_token="fake-refresh",
                                                    scope=c._SCOPES[name], expires_in=3600))
        return self.call(name, action="finish", code="one-time", verifier="v" * 64)

    def test_all_flows(self):
        for name in c._SCOPES:
            with self.subTest(provider=name):
                self.assertEqual(self.call("status").json()[name]["status"], "Environment")
                url = self.call(name, action="start", state="nonce", challenge="c" * 43).json()["url"]
                query = parse_qs(urlsplit(url).query)
                if name == "outlook":
                    self.assertEqual(query["code_challenge_method"], ["S256"])
                    self.assertEqual(query["client_id"], ["app"])
                    self.assertIn("offline_access", query["scope"][0])
                    self.assertEqual(urlsplit(url).hostname, "login.microsoftonline.com")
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

    def workspace(self, op, **fields):
        return self.call("outlook", action="workspace", payload={
            "account": "test@example.org", "op": op, **fields,
        })

    def test_microsoft_permissions_and_reconnect(self):
        self.assertTrue(self.connect("outlook").is_success)
        self.assertEqual(self.post.call_args.kwargs["data"]["code_verifier"], "v" * 64)
        old = c.record("outlook")
        self.assertEqual(old["account"], "test@example.org")
        self.post.return_value = self.response(dict(access_token="bad", refresh_token="bad", scope="User.Read"))
        self.assertEqual(self.call("outlook", action="finish", code="code", verifier="v").status_code, 403)
        self.graph.return_value = self.response({}, 403)
        self.assertFalse(self.connect("outlook").is_success)
        self.assertEqual(c.record("outlook"), old)
        self.assertEqual(self.workspace("send", account="other@example.org").status_code, 409)
        self.call("outlook", action="disconnect")
        self.assertEqual(self.workspace("inbox").status_code, 409)

    def test_microsoft_mail(self):
        self.assertTrue(self.connect("outlook").is_success)
        self.graph.return_value = self.response({"value": [{"subject": "Hello"}]})
        self.assertEqual(self.workspace("inbox").json()["items"][0]["subject"], "Hello")
        self.graph.return_value = self.response({"body": {"content": "Mail text"}})
        self.assertEqual(self.workspace("read", id="a/b").json()["text"], "Mail text")
        self.assertTrue(self.graph.call_args.args[1].endswith("/inbox/messages/a%2Fb"))
        for op, path in (("draft", "/messages"), ("send", "/sendMail")):
            result = self.workspace(op, to="a@example.org", subject="Hello", body="Test")
            self.assertTrue(result.is_success)
            self.assertTrue(self.graph.call_args.args[1].endswith(path))
            self.assertEqual(self.graph.call_args.args[0], "POST")
            self.assertEqual(self.graph.call_args.kwargs["headers"]["Authorization"], "Bearer fake-access")
        self.assertEqual(self.workspace("send", to="invalid", subject="Hi", body="Text").status_code, 400)

    def test_microsoft_calendar(self):
        self.assertTrue(self.connect("outlook").is_success)
        self.graph.return_value = self.response({"value": [{"isCancelled": True}, {"id": "ok"}]})
        self.assertEqual(self.workspace("calendar").json()["items"], [{"id": "ok"}])
        event = dict(subject="Review", start="2027-01-04T15:00:00+05:30", end="2027-01-04T16:00:00+05:30")
        self.assertTrue(self.workspace("create", attendees="test@example.org", **event).is_success)
        data = self.graph.call_args.kwargs["json"]
        self.assertEqual(data["start"]["dateTime"], "2027-01-04T09:30:00")
        self.assertEqual(data["attendees"][0]["type"], "required")
        self.graph.return_value = self.response({"isOrganizer": True, "type": "singleInstance"})
        self.assertTrue(self.workspace("update", id="123", **event).is_success)
        self.assertEqual(self.graph.call_args.args[0], "PATCH")
        self.assertNotIn("attendees", self.graph.call_args.kwargs["json"])
        event["end"] = event["start"]
        self.assertEqual(self.workspace("create", **event).status_code, 400)
