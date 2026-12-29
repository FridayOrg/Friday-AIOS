"""Live Google Calendar integration — the real-time source of truth for meeting
data, replacing mock-data/calendar.json (left in the repo, just no longer read).

Authenticates via an OAuth refresh token (GOOGLE_CLIENT_ID/_SECRET/_REFRESH_TOKEN +
GOOGLE_CALENDAR_ID in .env) rather than a service-account key — the Google Cloud
project this app runs under has an org policy blocking service-account key
creation (iam.disableServiceAccountKeyCreation), so a one-time interactive consent
(done once via `npx @cocal/google-calendar-mcp auth`) plus its long-lived refresh
token is the credential used here instead. The refresh token lets the backend
mint new access tokens indefinitely with no further browser login, same as a
service account would have, just issued under the founder's own Google account
rather than a separate machine identity.

Returns the same {"calendar": {"meetings": [...]}} document shape calendar.json
used to provide, with each meeting shaped like the old mock's records (id, name,
category, priority, time, duration_minutes, mode, attendees, agenda, date) — so
context_loader.py and the frontend need no shape changes downstream. Google
Calendar events have no category/priority/mode fields at all, so those three are
inferred from the event title (see _classify) rather than sourced from the API.

Never raises: any failure (missing config, unreachable, unauthenticated, no
events) logs a warning and returns an empty meetings list, so a Calendar outage
degrades gracefully instead of breaking the agent or dashboard.
"""

import logging
import time
from datetime import datetime, timedelta
from functools import lru_cache

from . import connectors
from urllib.parse import quote

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials

from .config import (
    GOOGLE_CALENDAR_ID,
    GOOGLE_CALENDAR_WRITE_REFRESH_TOKEN,
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    GOOGLE_REFRESH_TOKEN,
)

logger = logging.getLogger(__name__)

# Must match the scope GOOGLE_REFRESH_TOKEN was actually granted with (the
# google-calendar-mcp CLI auth flow issues full "calendar" scope, not
# "calendar.readonly") — requesting a narrower/different scope on refresh gets
# a flat "invalid_scope" rejection from Google's token endpoint rather than a
# graceful downgrade, so this must stay in sync with however the token was minted.
_SCOPES = ["https://www.googleapis.com/auth/calendar"]
_WRITE_SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events"
_TIMEOUT_SECONDS = 8

# Building one system prompt calls fetch_meetings() twice (schedule digest + the raw
# mock-data-style dump) — cache briefly so that costs one Calendar API round trip,
# not two, and a slow/unreachable Calendar doesn't double request latency.
_CACHE_TTL_SECONDS = 30
_cache_meetings: list[dict] | None = None
_cache_expires_at: float = 0.0

# Google Calendar events carry no category/priority/mode — infer them from the
# title since the old mock data always did. First matching keyword wins; anything
# else defaults to ("Meeting", "medium").
_KEYWORD_RULES: list[tuple[tuple[str, ...], tuple[str, str]]] = [
    (("board",), ("Board", "high")),
    (("budget", "finance"), ("Budget", "high")),
    (("client",), ("Client", "high")),
    (("standup", "stand-up", "sync"), ("Standup", "medium")),
    (("interview", "hiring"), ("Hiring", "medium")),
]


def _classify(title: str) -> tuple[str, str]:
    lowered = title.lower()
    for keywords, result in _KEYWORD_RULES:
        if any(k in lowered for k in keywords):
            return result
    return ("Meeting", "medium")


@lru_cache(maxsize=1)
def _credentials() -> Credentials | None:
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN):
        logger.warning(
            "GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET/GOOGLE_REFRESH_TOKEN not fully "
            "set; live calendar disabled."
        )
        return None
    return Credentials(
        token=None,
        refresh_token=GOOGLE_REFRESH_TOKEN,
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        token_uri="https://oauth2.googleapis.com/token",
        scopes=_SCOPES,
    )


def _access_token() -> str | None:
    """Reuses the cached access token while it's still valid instead of
    refreshing on every call — see gmail_client._access_token's docstring for
    why an unconditional refresh() here was both wasteful and a source of
    contention between concurrent calls."""
    if connectors.record("calendar") is not None:
        return connectors.access("calendar")
    creds = _credentials()
    if creds is None:
        return None
    try:
        if not creds.valid:
            creds.refresh(GoogleAuthRequest())
        return creds.token
    except Exception as e:  # noqa: BLE001 - any auth failure just disables live calendar
        logger.warning("Google Calendar authentication failed: %s", e)
        return None


_FETCH_WINDOW_DAYS = 30


def _week_bounds(now: datetime) -> tuple[str, str]:
    """Monday 00:00 of `now`'s week through _FETCH_WINDOW_DAYS days later, as
    RFC3339 with an explicit UTC offset (Google's Calendar API requires one).
    Was a strict single calendar week (hence the name, kept so the one call
    site below didn't need renaming) until the frontend's "next 3 days WITH a
    meeting" Calendar card (CeoDashboard.tsx's daysNext3) needed to search
    further ahead than "the rest of this week" to find 3 such days — a real
    week-only window silently capped that search whenever today fell late in
    the week. Starting from Monday (not `now`) keeps any "earlier this week"
    framing the AI's system prompt relies on intact."""
    monday = now.date() - timedelta(days=now.weekday())
    start = datetime.combine(monday, datetime.min.time())
    end = start + timedelta(days=_FETCH_WINDOW_DAYS)
    if now.tzinfo is not None:
        start, end = start.replace(tzinfo=now.tzinfo), end.replace(tzinfo=now.tzinfo)
    else:
        # Naive local time (no FRIDAY_TZ set) — astimezone() on a naive datetime
        # assumes it's already local and attaches the correct UTC offset without
        # changing the wall-clock value, which is exactly what RFC3339 needs here.
        start, end = start.astimezone(), end.astimezone()
    return start.isoformat(), end.isoformat()


def _parse_event(event: dict) -> dict | None:
    title = event.get("summary") or "(untitled)"
    start = event.get("start", {})
    end = event.get("end", {})

    date_str = start.get("date")  # all-day event: date only, no time
    time_str = None
    duration_minutes = None

    start_dt_raw = start.get("dateTime")
    if start_dt_raw:
        start_dt = datetime.fromisoformat(start_dt_raw)
        date_str = start_dt.date().isoformat()
        time_str = start_dt.strftime("%H:%M")
        end_dt_raw = end.get("dateTime")
        if end_dt_raw:
            end_dt = datetime.fromisoformat(end_dt_raw)
            duration_minutes = int((end_dt - start_dt).total_seconds() // 60)

    if not date_str:
        return None  # no usable date at all - skip this event

    category, priority = _classify(title)
    mode = "online" if (event.get("hangoutLink") or event.get("conferenceData")) else "offline"
    attendees = [
        a.get("displayName") or a.get("email")
        for a in event.get("attendees", [])
        if a.get("displayName") or a.get("email")
    ]

    return {
        "id": event.get("id", ""),
        "name": title,
        "category": category,
        "priority": priority,
        "time": time_str,
        "duration_minutes": duration_minutes,
        "mode": mode,
        "attendees": attendees,
        "agenda": event.get("description"),
        "date": date_str,
    }


def fetch_meetings(now: datetime) -> list[dict]:
    """Live meetings for the current week, in the exact shape mock-data/calendar.json
    used to provide. Empty list (never an exception) on any failure — missing
    config, unauthenticated, unreachable, or genuinely no events on the calendar.
    Cached briefly (see _CACHE_TTL_SECONDS) since one prompt build calls this twice."""
    global _cache_meetings, _cache_expires_at
    ts = time.monotonic()
    if _cache_meetings is not None and ts < _cache_expires_at:
        return _cache_meetings

    meetings = _fetch_meetings_uncached(now)
    _cache_meetings = meetings
    _cache_expires_at = ts + _CACHE_TTL_SECONDS
    return meetings


def _invalidate_meetings_cache() -> None:
    """Forces the next fetch_meetings() call to hit Google Calendar directly
    instead of serving up to _CACHE_TTL_SECONDS of stale data — called after
    create_event() succeeds so a just-scheduled meeting shows up on the
    dashboard/agent immediately rather than after the cache naturally expires."""
    global _cache_expires_at
    _cache_expires_at = 0.0


def _fetch_meetings_uncached(now: datetime) -> list[dict]:
    time_min, time_max = _week_bounds(now)
    return _fetch_events_between(time_min, time_max)


def fetch_meetings_window(now: datetime, days_back: int, days_forward: int) -> list[dict]:
    """Live meetings in an explicit [today - days_back, today + days_forward]
    window, independent of fetch_meetings()'s cached "current week forward"
    window — used by playbook.py's evidence matching, which needs to see
    recent PAST meetings too (e.g. "technical review completed"), not just
    upcoming ones. Not cached: callers needing repeat-call efficiency within
    one request should call this once and reuse the result, same as
    build_actions() already does for fetch_meetings(). Same never-raises
    convention as every other read function here."""
    start = now - timedelta(days=days_back)
    end = now + timedelta(days=days_forward)
    if now.tzinfo is not None:
        start, end = start.replace(tzinfo=now.tzinfo), end.replace(tzinfo=now.tzinfo)
    else:
        start, end = start.astimezone(), end.astimezone()
    return _fetch_events_between(start.isoformat(), end.isoformat())


def _fetch_events_between(time_min: str, time_max: str) -> list[dict]:
    token = _access_token()
    if token is None:
        return []
    calendar_id = "primary" if connectors.record("calendar") is not None else GOOGLE_CALENDAR_ID
    if not calendar_id:
        logger.warning("GOOGLE_CALENDAR_ID not set; live calendar disabled.")
        return []

    url = _EVENTS_URL.format(calendar_id=quote(calendar_id, safe=""))
    try:
        response = httpx.get(
            url,
            params={
                "timeMin": time_min,
                "timeMax": time_max,
                "singleEvents": "true",
                "orderBy": "startTime",
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as e:
        logger.warning(
            "Google Calendar API error %s: %s", e.response.status_code, e.response.text[:200]
        )
        return []
    except httpx.HTTPError as e:
        logger.warning("Google Calendar unreachable: %s", e)
        return []

    items = response.json().get("items", [])
    return [m for m in (_parse_event(e) for e in items) if m is not None]


def fetch_calendar_document(now: datetime) -> dict:
    """The full document shape context_loader.py / the frontend expect in place of
    calendar.json's parsed contents: {"calendar": {"meetings": [...]}}."""
    return {"calendar": {"meetings": fetch_meetings(now)}}


# ---------------------------------------------------------------------------
# WRITE PATH — event creation. Only ever called from main.py's
# POST /calendar/events, itself only ever called after the user explicitly
# clicks "Confirm & Schedule" on a proposal Ask Friday drafted (see
# ANALYST_HEADER in context_loader.py) — never invoked directly from a chat
# reply. Uses GOOGLE_CALENDAR_WRITE_REFRESH_TOKEN, a separate credential from
# the readonly one fetch_meetings() above uses.
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _write_credentials() -> Credentials | None:
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_CALENDAR_WRITE_REFRESH_TOKEN):
        logger.warning(
            "GOOGLE_CLIENT_ID/GOOGLE_CLIENT_SECRET/GOOGLE_CALENDAR_WRITE_REFRESH_TOKEN "
            "not fully set; calendar event creation disabled."
        )
        return None
    return Credentials(
        token=None,
        refresh_token=GOOGLE_CALENDAR_WRITE_REFRESH_TOKEN,
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        token_uri="https://oauth2.googleapis.com/token",
        scopes=_WRITE_SCOPES,
    )


def _write_access_token() -> str | None:
    if connectors.record("calendar") is not None:
        return connectors.access("calendar")
    creds = _write_credentials()
    if creds is None:
        return None
    try:
        if not creds.valid:
            creds.refresh(GoogleAuthRequest())
        return creds.token
    except Exception as e:  # noqa: BLE001 - any auth failure just disables event creation
        logger.warning("Google Calendar write authentication failed: %s", e)
        return None


class CalendarWriteError(Exception):
    """Raised by create_event() with a message safe to show the user directly
    (never a raw exception string) — main.py turns this into a 4xx response
    rather than a 500, since these are all "can't do this" not "server broke"
    conditions (not configured, Google rejected the request, unreachable)."""


def create_event(
    calendar_id: str,
    title: str,
    start_iso: str,
    end_iso: str,
    attendees: list[str] | None = None,
    description: str | None = None,
) -> dict:
    """Creates a single Google Calendar event. start_iso/end_iso must be
    RFC3339 with an explicit UTC offset (same requirement as the read path).
    Returns {"id", "html_link"} on success. Raises CalendarWriteError (never
    a raw exception) on any failure — unlike every read function in this
    module, a write failure must NOT be silently swallowed into an empty
    result, since the caller (main.py) needs to tell the user it didn't
    actually get booked rather than reporting success."""
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_CALENDAR_WRITE_REFRESH_TOKEN):
        raise CalendarWriteError(
            "Calendar write access isn't configured yet (GOOGLE_CALENDAR_WRITE_REFRESH_TOKEN "
            "missing) — this meeting was not created."
        )
    token = _write_access_token()
    if token is None:
        raise CalendarWriteError(
            "Google rejected the stored calendar write credentials (the token may have "
            "expired or been revoked) — this meeting was not created. Re-run the write-token "
            "setup script to fix this."
        )

    body = {
        "summary": title,
        "start": {"dateTime": start_iso},
        "end": {"dateTime": end_iso},
    }
    if description:
        body["description"] = description
    if attendees:
        body["attendees"] = [{"email": a} for a in attendees]

    url = _EVENTS_URL.format(calendar_id=quote(calendar_id, safe=""))
    try:
        response = httpx.post(
            url,
            params={"sendUpdates": "all"},  # emails real invites to attendees
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            timeout=_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as e:
        logger.warning(
            "Google Calendar event creation failed %s: %s", e.response.status_code, e.response.text[:300]
        )
        raise CalendarWriteError(
            f"Google rejected the request (status {e.response.status_code}) — this meeting was not created."
        ) from e
    except httpx.HTTPError as e:
        logger.warning("Google Calendar unreachable while creating event: %s", e)
        raise CalendarWriteError("Could not reach Google Calendar — this meeting was not created.") from e

    created = response.json()
    _invalidate_meetings_cache()
    return {"id": created.get("id", ""), "html_link": created.get("htmlLink", "")}
