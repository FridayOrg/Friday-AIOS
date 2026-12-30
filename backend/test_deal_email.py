import base64
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

import httpx

from .app import deal_email as d

DEAL = dict(contacts=["Pat@Elsewhere.org"], companies=["North Star"],
            domains=["www.northstar.co", "gmail.com"], deal="Atlas Rollout")


def message(mid="a", days=1, sender="pat@elsewhere.org", recipient="me@gmail.com",
            subject="Hello", body="Checking in", labels=("INBOX",), extra=None):
    headers = {"From": sender, "To": recipient, "Subject": subject, **(extra or {})}
    stamp = datetime.now(timezone.utc) - timedelta(days=days)
    return {"id": mid, "threadId": "thread" + mid, "internalDate": str(int(stamp.timestamp() * 1000)),
            "labelIds": labels, "payload": {"mimeType": "text/plain",
            "headers": [{"name": k, "value": v} for k, v in headers.items()],
            "body": {"data": base64.urlsafe_b64encode(body.encode()).decode()}}}


class EmailTests(unittest.TestCase):
    def search(self, *rows):
        seen = []
        def handle(req):
            key = req.url.path.split("/")[-1]
            if key == "profile":
                return httpx.Response(200, json={"emailAddress": "me@gmail.com"})
            if key == "messages":
                q = req.url.params["q"]
                for term in ['newer_than:90d', 'from:"pat@elsewhere.org"', 'to:"@northstar.co"',
                             '"north star"', '"atlas rollout"']:
                    self.assertIn(term, q)
                self.assertNotIn("@gmail.com", q)
                if not rows:
                    return httpx.Response(204)
                return httpx.Response(200, json={"messages": [{"id": row["id"]} for row in rows]})
            seen.append(key)
            return httpx.Response(200, json=next(r for r in rows if r["id"] == key))

        with httpx.Client(transport=httpx.MockTransport(handle), base_url="https://example.org/") as client:
            result = d._search(client, DEAL)
        self.assertEqual(len(seen), len(set(seen)))
        return result

    def test_direction_latest_and_link(self):
        out = message("b", sender="me@gmail.com", recipient="sales@northstar.co", labels=["SENT"])
        result = self.search(message(days=40), out, out)["email"]
        self.assertEqual(result["direction"], "Outgoing")
        self.assertEqual(result["reason"], "Company domain")
        self.assertEqual(result["recipient"], "sales@northstar.co")
        self.assertTrue(result["url"].endswith("#all/threadb"))
        self.assertEqual(self.search(message(days=89))["email"]["direction"], "Incoming")

    def test_body_and_subject(self):
        for phrase, label in [("North Star", "Company"), ("Atlas Rollout", "Deal")]:
            for field in ("subject", "body"):
                row = message(sender="other@external.org", **{field: "Review " + phrase})
                self.assertIn(label, self.search(row)["email"]["reason"])
        weak = message("b", sender="other@external.org", body="Review North Star")
        self.assertEqual(self.search(weak, message(days=10))["email"]["reason"], "HubSpot contact")

    def test_exclusions(self):
        for row in (message(days=91), message(labels=["DRAFT"]), message(subject="Automatic reply: North Star"),
                    message(sender="no-reply@northstar.co"), message(sender="mailer-daemon@northstar.co"),
                    message(extra={"Auto-Submitted": "auto-replied"}), message(sender="other@gmail.com"),
                    message(sender="other@notnorthstar.co"), message(sender="other@external.org",
                    body="Thanks\nOn Wednesday Pat wrote: North Star")):
            self.assertEqual(self.search(row)["status"], "empty")
        self.assertEqual(self.search()["status"], "empty")

    def test_missing_credentials_and_errors(self):
        with patch.object(d.gmail, "_access_token", return_value=None):
            self.assertEqual(d.signal("123")["status"], "disconnected")
        with patch.object(d.gmail, "_access_token", return_value="token"), patch.object(d, "_deal", return_value=DEAL):
            with patch.object(d, "_search", side_effect=httpx.ReadTimeout("timeout")):
                self.assertEqual(d.signal("123")["status"], "unavailable")
            with patch.object(d, "_deal", side_effect=httpx.ReadTimeout("timeout")):
                self.assertEqual(d.signal("123")["status"], "crm_error")

    def test_multiple_associations(self):
        with patch.object(d.hubspot, "_headers", return_value={}), patch.object(d.hubspot, "_client") as client:
            client.get.return_value.json.return_value = {
                "properties": {"dealname": "Atlas Rollout"},
                "associations": {"contacts": {"results": [{"id": "2"}, {"id": "3"}]}}}
            client.post.return_value.json.return_value = {"results": [
                {"properties": {"email": "a@x.com", "hs_additional_emails": "b@x.com;c@x.com"}},
                {"properties": {"email": "d@x.com"}}]}
            criteria = d._criteria(d._deal("123"), "me@example.org")
            self.assertEqual(len(criteria[0]), 4)
            self.assertEqual(len(client.post.call_args.kwargs["json"]["inputs"]), 2)
