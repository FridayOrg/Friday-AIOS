"""Single-process workspace connectors. No customer tokens cross the browser boundary."""
import json
import os
from pathlib import Path
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet
from fastapi import APIRouter, Header, HTTPException

from . import config, db, outlook_client

router = APIRouter(prefix="/integrations")
_LOCK = threading.RLock()
_records = {}
_GOOGLE = "https://www.googleapis.com/auth/"
_SCOPES = {
    "outlook": "offline_access User.Read Mail.ReadWrite Mail.Send Calendars.ReadWrite",
    "gmail": _GOOGLE + "gmail.readonly " + _GOOGLE + "gmail.send",
    "calendar": _GOOGLE + "calendar.events",
    "fathom": "public_api",
    "hubspot": "oauth crm.objects.contacts.read crm.objects.companies.read crm.objects.deals.read crm.objects.owners.read",
}
_AUTH = {
    "microsoft": "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
    "google": "https://accounts.google.com/o/oauth2/v2/auth",
    "hubspot": "https://app.hubspot.com/oauth/authorize",
    "fathom": "https://fathom.video/external/v1/oauth2/authorize",
}
_TOKEN = {
    "microsoft": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
    "google": "https://oauth2.googleapis.com/token",
    "hubspot": "https://api.hubapi.com/oauth/v3/token",
    "fathom": "https://api.fathom.ai/external/v1/oauth2/token",
}
_LEGACY = {
    "outlook": None,
    "gmail": config.GMAIL_REFRESH_TOKEN,
    "calendar": config.GOOGLE_REFRESH_TOKEN,
    "hubspot": config.HUBSPOT_ACCESS_TOKEN,
    "fathom": config.FATHOM_API_KEY,
}


def _vendor(provider):
    if provider == "outlook":
        return "microsoft"
    return "google" if provider in ("gmail", "calendar") else provider


def _client(provider):
    prefix = "GOOGLE_WEB" if _vendor(provider) == "google" else _vendor(provider).upper()
    return {field: os.getenv(prefix + "_" + field.upper()) for field in ("client_id", "client_secret")}


def _callback(provider):
    return os.environ["CONNECTOR_ORIGIN"].rstrip("/") + "/api/integrations/" + provider


def _key(provider):
    owner = "workspace" if provider == "hubspot" else "user:default"
    return f"connector:{os.getenv('CONNECTOR_WORKSPACE', 'default')}:{owner}:{provider}"


def _cipher():
    return Fernet(os.environ["CONNECTOR_ENCRYPTION_KEY"].encode())


def _local_path(key):
    # Opt-in local development store. Never write local test grants to shared Postgres.
    return config.ROOT_DIR / ".connectors" / hashlib.sha256(key.encode()).hexdigest()


def _read(key):
    if os.getenv("CONNECTOR_STORAGE") != "local":
        return db.get_setting(key)
    try:
        return _local_path(key).read_text(encoding="ascii")
    except FileNotFoundError:
        return None


def record(provider):
    """None means untouched legacy setup. An empty dict explicitly disables it."""
    if not os.getenv("CONNECTOR_ENCRYPTION_KEY"):
        return None
    key = _key(provider)
    with _LOCK:
        if key not in _records:
            raw = _read(key)
            if raw is None:
                _records[key] = None
            else:
                saved = json.loads(_cipher().decrypt(raw.encode()))
                if saved["key"] != key:
                    raise ValueError("Wrong connector record")
                _records[key] = saved["data"]
        return _records[key]


def _save(provider, data):
    key = _key(provider)
    raw = json.dumps({"key": key, "data": data}).encode()
    encrypted = _cipher().encrypt(raw)
    if os.getenv("CONNECTOR_STORAGE") == "local":
        path = _local_path(key)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(encrypted)
        tmp.replace(path)
    else:
        db.set_setting(key, encrypted.decode())
    _records[key] = data


def _exchange(provider, **grant):
    response = httpx.post(_TOKEN[_vendor(provider)], data={**_client(provider), **grant}, timeout=15)
    response.raise_for_status()
    data = response.json()
    refresh = data.get("refresh_token") or grant.get("refresh_token")
    if not refresh or not data.get("access_token"):
        raise ValueError("Missing offline access")
    if provider == "outlook" and grant["grant_type"] == "authorization_code":
        granted = {s.split("/")[-1].lower() for s in data.get("scope", "").split()}
        required = set(_SCOPES[provider].lower().split()) - {"offline_access"}
        if not required <= granted:
            raise HTTPException(403, "Missing Microsoft permissions.")
    if _vendor(provider) == "google" and grant["grant_type"] == "authorization_code" and not set(_SCOPES[provider].split()) <= set(data.get("scope", "").split()):
        raise ValueError("Incomplete permissions")
    return {"access": data["access_token"], "refresh": refresh,
            "expires": time.time() + int(data.get("expires_in", 3600))}


def access(provider):
    with _LOCK:
        saved = record(provider)
        if saved is None:
            return _LEGACY[provider]
        if not saved:
            return None
        if saved["expires"] <= time.time() + 90:
            try:
                saved = {**saved, **_exchange(provider, grant_type="refresh_token", refresh_token=saved["refresh"])}
                _save(provider, saved)
            except Exception:
                return None
        return saved["access"]


def _verify(provider, token):
    urls = {
        "gmail": "https://gmail.googleapis.com/gmail/v1/users/me/profile",
        "calendar": "https://www.googleapis.com/calendar/v3/calendars/primary/events?maxResults=1",
        "fathom": "https://api.fathom.ai/external/v1/meetings",
        "hubspot": "https://api.hubapi.com/crm/v3/objects/deals?limit=1",
    }
    httpx.get(urls[provider], headers={"Authorization": "Bearer " + token}, timeout=15).raise_for_status()


def _clear_cache(provider):
    from . import calendar_client, gmail_client, hubspot_client
    if provider == "gmail":
        gmail_client._cache_emails = None
        gmail_client._credentials.cache_clear()
        gmail_client._send_credentials.cache_clear()
    elif provider == "calendar":
        calendar_client._invalidate_meetings_cache()
        calendar_client._credentials.cache_clear()
        calendar_client._write_credentials.cache_clear()
    elif provider == "hubspot":
        with hubspot_client._snapshot_lock:
            hubspot_client._snapshot = None


def _status(provider):
    saved = record(provider)
    status = "Disconnected"
    if saved is None and _LEGACY[provider]:
        status = "Environment"
    elif saved:
        status = "Connected" if access(provider) else "Reconnect"
    return {"status": status, "ready": all(_client(provider).values())}


def _authorize(x_connector_secret: str):
    secret = os.getenv("CONNECTOR_SECRET")
    if not secret or not secrets.compare_digest(x_connector_secret.encode(), secret.encode()):
        raise HTTPException(403, "Connector admin access required.")


@router.get("/gmail/deals/{deal_id}")
def deal_email_signal(deal_id: str, x_connector_secret: str = Header("")):
    _authorize(x_connector_secret)
    from .deal_email import signal
    return signal(deal_id)


@router.post("/{provider}")
def manage(provider: str, body: dict, x_connector_secret: str = Header("")):
    _authorize(x_connector_secret)
    if not os.getenv("CONNECTOR_ORIGIN") or not os.getenv("CONNECTOR_ENCRYPTION_KEY"):
        raise HTTPException(503, "Configure connector origin and encryption key.")
    try:
        if provider == "status":
            return {name: _status(name) for name in _SCOPES}
        if provider not in _SCOPES:
            raise HTTPException(404, "Unknown integration.")
        action = body.get("action")
        if provider == "outlook" and action == "workspace":
            with _LOCK:
                token = access(provider)
                account = (record(provider) or {}).get("account")
            if not token or not account:
                raise HTTPException(409, "Reconnect Outlook.")
            return outlook_client.run(token, account, body.get("payload"))
        if action == "disconnect":
            data = {}
        else:
            client = _client(provider)
            if not all(client.values()):
                raise HTTPException(409, "OAuth app credentials required.")
            if action == "start" and body.get("state"):
                params = dict(client_id=client["client_id"], redirect_uri=_callback(provider),
                              response_type="code", scope=_SCOPES[provider], state=body["state"])
                if _vendor(provider) == "google":
                    params.update(access_type="offline", prompt="consent select_account")
                if provider == "outlook":
                    params.update(prompt="select_account", code_challenge=body["challenge"],
                                  code_challenge_method="S256")
                return {"url": _AUTH[_vendor(provider)] + "?" + urlencode(params)}
            if action != "finish" or not body.get("code"):
                raise HTTPException(400, "Invalid connection request.")
            extra = {"code_verifier": body["verifier"]} if provider == "outlook" else {}
            data = _exchange(provider, grant_type="authorization_code", code=body["code"],
                             redirect_uri=_callback(provider), **extra)
            if provider == "outlook":
                data["account"] = outlook_client.verify(data["access"])
            else:
                _verify(provider, data["access"])
        with _LOCK:
            _save(provider, data)
        _clear_cache(provider)
        return {"ok": True}
    except HTTPException:
        raise
    except httpx.HTTPError:
        raise HTTPException(502, "Provider authorization failed. Check app settings and permissions.") from None
    except Exception:
        raise HTTPException(503, "Check connector storage, app credentials and permissions.") from None
