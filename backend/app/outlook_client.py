"""Delegated Microsoft Graph operations for the signed-in workspace admin."""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx
from fastapi import HTTPException

_BASE = "https://graph.microsoft.com/v1.0/me"
_MAIL = "id,subject,from,receivedDateTime,bodyPreview"
_EVENT = "id,subject,start,end,isAllDay,isCancelled,isOrganizer,type"


def _request(token, method, path, **kwargs):
    try:
        response = httpx.request(method, _BASE + path, timeout=20, headers={
            "Authorization": "Bearer " + token,
            "Prefer": 'outlook.timezone="UTC", outlook.body-content-type="text"',
        }, **kwargs)
        response.raise_for_status()
        return response.json() if response.content else {}
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        message = {
            401: "Microsoft authorization expired. Reconnect Outlook.",
            403: "Check Microsoft Graph permissions and mailbox access.",
            404: "Mailbox or item unavailable. Check your Outlook account and refresh.",
            429: "Microsoft is limiting requests. Try again later.",
        }.get(status, "Microsoft could not complete this request. Check Outlook before retrying.")
        raise HTTPException(502, message) from None
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, "No confirmation from Microsoft. Check Outlook before retrying.") from None


def verify(token):
    profile = _request(token, "GET", "", params={"$select": "mail,userPrincipalName"})
    address = profile.get("mail") or profile["userPrincipalName"]
    # A Microsoft login alone does not imply a provisioned Exchange mailbox.
    for path in ("/mailFolders/inbox/messages", "/events"):
        _request(token, "GET", path, params={"$top": 1, "$select": "id"})
    return address


def _text(payload, key, limit=255):
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise HTTPException(400, "Invalid " + key)
    return value.strip()


def _date(payload, key):
    try:
        dt = datetime.fromisoformat(_text(payload, key))
        if not dt.tzinfo:
            raise ValueError
        return dt.astimezone(timezone.utc)
    except ValueError:
        raise HTTPException(400, "Use a valid date and time with a timezone.") from None


def _utc(value):
    return {"dateTime": value.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}


def _people(addresses):
    result = []
    for address in addresses.split(","):
        address = address.strip()
        if not re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+", address):
            raise HTTPException(400, "Check the email addresses.")
        result.append({"emailAddress": {"address": address}})
    return result


def _item_id(payload):
    event_id = _text(payload, "id", 1024)
    if event_id in (".", ".."):
        raise HTTPException(400, "Invalid event.")
    return quote(event_id, safe="")


def run(token, account, payload):
    if not isinstance(payload, dict):
        raise HTTPException(400, "Invalid Outlook request.")
    op = payload.get("op")
    if op == "inbox":
        data = _request(token, "GET", "/mailFolders/inbox/messages", params={
            "$top": 15, "$select": _MAIL, "$orderby": "receivedDateTime desc"})
        return {"account": account, "items": data["value"]}
    if op == "calendar":
        now = datetime.now(timezone.utc)
        data = _request(token, "GET", "/calendarView", params={
            "startDateTime": now.isoformat(), "endDateTime": (now + timedelta(days=14)).isoformat(),
            "$top": 50, "$select": _EVENT, "$orderby": "start/dateTime"})
        return {"account": account, "items": [e for e in data["value"] if not e.get("isCancelled")]}
    if payload.get("account") != account:
        raise HTTPException(409, "The connected account changed. Reopen Outlook.")
    if op == "read":
        message = _request(token, "GET", "/mailFolders/inbox/messages/" + _item_id(payload),
                           params={"$select": "body"})
        return {"text": message["body"]["content"]}
    subject = _text(payload, "subject")
    if op in ("draft", "send"):
        message = {"subject": subject, "body": {"contentType": "Text", "content": _text(payload, "body", 50000)},
                   "toRecipients": _people(_text(payload, "to", 2000))}
        if op == "draft":
            _request(token, "POST", "/messages", json=message)
            return {"message": "Saved to Outlook Drafts."}
        _request(token, "POST", "/sendMail", json={"message": message})
        return {"message": "Microsoft accepted the email for sending."}
    if op in ("create", "update"):
        start, end = _date(payload, "start"), _date(payload, "end")
        if end <= start:
            raise HTTPException(400, "End time must be after start time.")
        event = {"subject": subject, "start": _utc(start), "end": _utc(end)}
        if op == "update":
            path = "/events/" + _item_id(payload)
            existing = _request(token, "GET", path, params={"$select": "isOrganizer,isAllDay,type"})
            if not existing.get("isOrganizer") or existing.get("isAllDay") or existing.get("type") != "singleInstance":
                raise HTTPException(400, "Edit this event directly in Outlook.")
            _request(token, "PATCH", path, json=event)
            return {"message": "Event updated."}
        if payload.get("attendees"):
            event["attendees"] = [dict(person, type="required") for person in _people(_text(payload, "attendees", 2000))]
        _request(token, "POST", "/events", json=event)
        return {"message": "Event scheduled."}
    raise HTTPException(400, "Unsupported Outlook action.")
