"""
Friday backend — FastAPI app.

Endpoints:
  GET  /health         — liveness check
  POST /ask            — ask Friday any question; routed to one of two agents below
  POST /ask/stream     — same as /ask, but streams the answer as it's generated (SSE)
  GET  /daily-brief     — fixed "what needs my attention today" briefing
  GET  /calendar        — live meetings for the current week (see calendar_client.py),
                           in the same shape mock-data/calendar.json used to provide;
                           the frontend calls this instead of reading that file directly
  GET  /actions         — Today's Priorities / Tasks, computed fresh on every call from
                           the Playbook rules (see actions_mapper.py / playbook.py)
  POST /webhooks/fathom  — Fathom's "new-meeting-content-ready" event; verifies the
                           signature, stores the meeting summary (see meeting_store.py)
  GET  /meeting-summaries — stored Fathom meeting summaries, most recent first
  POST /meeting-summaries/refresh — backfill/refresh via Fathom's REST API directly
                           (see fathom_client.py), separate from the webhook path
  PATCH /meeting-summaries/{recording_id}/action-items/{index} — sets/clears the
                           CEO's own manually-tracked due date for one action
                           item; Fathom itself never provides one
  GET  /gmail/urgent    — cached list of inbox emails judged to need an immediate
                           reply (see gmail_client.py / email_urgency.py)
  POST /gmail/refresh    — forces a fresh Gmail fetch + urgency-classification pass
  GET  /industry-updates — top 2 most recent stored, LLM-filtered items for
                           each of "industry" and "competitor" (see
                           industry_client.py / industry_relevance.py /
                           industry_store.list_top_industry_updates)
  POST /industry-updates/refresh — fetches from Tavily + classifies + stores;
                           guarded by INDUSTRY_UPDATES_REFRESH_SECRET since a
                           scheduled GitHub Actions cron calls this, not a user
  GET  /crm/overview    — CEO CRM dashboard data sourced live from the CRM
                           (deals, pipeline, activities, contacts, risks, charts);
                           see hubspot_client.py / crm_metrics.py
  GET  /settings/revenue-target — the configured monthly revenue target used
                           by the Daily Brief's Revenue card (defaults if unset)
  PATCH /settings/revenue-target — sets the monthly revenue target
  GET  /settings/leads-prior-period — the CEO-entered prior-period leads count
                           used for the Daily Brief's leads %-change (null if unset;
                           the CRM source's lead data can't reliably be reconstructed
                           for a past period once records change, see crm_metrics.py)
  PATCH /settings/leads-prior-period — sets the prior-period leads count
  DELETE /settings/leads-prior-period — clears it back to unset (e.g. after a
                           CRM source switch invalidates a previously-recorded count)
  POST /calendar/events — creates a real Google Calendar event directly, given
                           full details (see calendar_client.py's create_event /
                           CalendarWriteError)
  POST /gmail/send      — sends a real email directly, given full details (see
                           gmail_client.py's send_email / GmailSendError). Ask
                           Friday's own chat flow never calls this directly on a
                           draft turn — only once the user explicitly confirms in
                           a later message (see _pending_email_draft /
                           _is_send_confirmation)

Two agents behind the one chat interface, picked automatically per message by a
cheap intent-classifier call (llm_client.classify_intent) — the user never has to
choose:
  - Daily Update: schedule/task/pipeline/revenue status lookups. Smaller prompt
    (mock-data only), always crisp bullets.
  - Analyst/Advisor: reasoning, recommendations, "why"/"should I" questions. Full
    context (company docs + mock data), allowed to go deeper when asked.
This is prompt-routing, not autonomous tool-calling agents — both still just read
the same context-stuffed prompt and respond; see backend/app/context_loader.py for
why (and when moving to real tool-calling will make sense: once mock-data files are
replaced by live connectors).

Scheduling: when the Analyst agent has a complete scheduling request (title, date,
time), it creates the Google Calendar event directly and immediately - no draft/
confirm step. This is an explicit, deliberate exception to CLAUDE.md's default
"externally-visible actions need approval first" rule, made at the founder's own
request after being told the tradeoff (a wrong date/time/attendee goes out as a real
invite with nothing to catch it first). See _execute_schedule_proposal below.
"""

import base64
import json
import logging
import re
from datetime import datetime, timedelta

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import company_context, connectors, actions_mapper, calendar_client, crm_metrics, db, fathom_client, gmail_client, industry_client, industry_store, meeting_store
from .config import GOOGLE_CALENDAR_ID, INDUSTRY_UPDATES_REFRESH_SECRET, now
from .industry_relevance import classify_updates
from .context_loader import (
    DAILY_BRIEF_PROMPT,
    build_analyst_system_prompt,
    build_daily_system_prompt,
    build_system_prompt,
)
from .llm_client import ask_friday, ask_friday_stream, classify_intent
from . import proposal_ai, proposal_brain
from .proposal_brain import TBD
from .proposal_docx import build_proposal_docx
from .voice import synthesize_stream

logger = logging.getLogger(__name__)


class ChatTurn(BaseModel):
    role: str  # "user" or "friday"
    text: str

app = FastAPI(title="Friday API", version="0.1.0")
app.include_router(connectors.router)
app.include_router(company_context.router)

# Permissive CORS for local MVP development only (frontend runs on a different port).
# Tighten this before any real deployment.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    question: str
    # Prior turns of the conversation, sent by the frontend's own in-memory chat
    # state (no DB yet). Optional so /ask keeps working for one-off callers that
    # don't send any.
    history: list[ChatTurn] | None = None


class ScheduledMeeting(BaseModel):
    title: str
    date: str  # "YYYY-MM-DD"
    time: str  # "HH:MM", 24h — matches the shape calendar_client.py's meetings use


class AskResponse(BaseModel):
    answer: str
    agent: str
    scheduled: ScheduledMeeting | None = None


def _route(question: str, history: list[dict] | None) -> tuple[str, str]:
    """Returns (agent_name, system_prompt) for a question."""
    agent = classify_intent(question, history)
    system_prompt = build_daily_system_prompt() if agent == "daily" else build_analyst_system_prompt()
    return agent, system_prompt


@app.on_event("startup")
def _init_db():
    """Creates the meeting_summaries table if needed. DATABASE_URL missing/bad
    just logs a warning — Fathom integration degrades to "no summaries stored"
    rather than blocking the rest of the app (calendar, chat, etc.) from starting."""
    try:
        db.init_db()
    except Exception as e:
        logger.warning("Could not initialize the database: %s", e)


@app.on_event("startup")
def _warm_crm_cache():
    """Starts fetching CRM data in the background as soon as the backend
    boots (e.g. after a Render cold start), so the first CRM/Home page load
    joins a fetch that's already underway instead of starting from zero."""
    crm_metrics.pd.warm_cache_in_background()


@app.on_event("startup")
def _warm_chat_context():
    """Builds the chat system prompt once in the background at boot. The first
    build is slow (live Gmail/CRM fetches, ~10s cold); doing it now fills those
    caches so the user's first message doesn't pay for it."""
    import threading

    def _warm():
        try:
            build_analyst_system_prompt()
        except Exception as e:
            logger.warning("Could not warm the chat context: %s", e)

    threading.Thread(target=_warm, daemon=True).start()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/calendar")
def calendar():
    return calendar_client.fetch_calendar_document(now())


@app.get("/actions")
def actions():
    """Today's Priorities / Tasks — Playbook rules computed fresh on every call
    (see actions_mapper.generate_actions), so due/overdue is always correct for
    the real current date rather than frozen at whenever a script last ran.
    generate_actions() now returns {"actions": [...], "warning": str | None} —
    `warning` is set when HubSpot itself is unreachable, or when this app
    isn't configured with a HubSpot connection at all (two different
    messages; see actions_mapper._WARNING_MESSAGES)."""
    return actions_mapper.generate_actions()


class ScheduleEventRequest(BaseModel):
    title: str
    date: str  # "YYYY-MM-DD"
    time: str  # "HH:MM", 24h
    duration_minutes: int = 30
    attendees: list[str] | None = None
    notes: str | None = None


def _schedule_event(req: ScheduleEventRequest) -> dict:
    """Shared by POST /calendar/events and the agent's auto-schedule path
    (see _execute_schedule_proposal below) — the actual Google Calendar
    write, date/time parsing included. Raises ValueError for a bad date/time,
    calendar_client.CalendarWriteError for anything Google-side."""
    calendar_id = "primary" if connectors.record("calendar") is not None else GOOGLE_CALENDAR_ID
    if not calendar_id:
        raise calendar_client.CalendarWriteError("GOOGLE_CALENDAR_ID not configured; cannot create events.")

    try:
        start = datetime.strptime(f"{req.date} {req.time}", "%Y-%m-%d %H:%M")
    except ValueError:
        raise ValueError("Invalid date/time.")
    start = start.astimezone() if now().tzinfo is None else start.replace(tzinfo=now().tzinfo)
    end = start + timedelta(minutes=req.duration_minutes)

    result = calendar_client.create_event(
        calendar_id=calendar_id,
        title=req.title,
        start_iso=start.isoformat(),
        end_iso=end.isoformat(),
        attendees=req.attendees,
        description=req.notes,
    )
    return {"start": start, **result}


@app.post("/calendar/events")
def create_calendar_event(req: ScheduleEventRequest):
    """Creates a real Google Calendar event directly (used by any external
    caller that already has full details - not exercised by Ask Friday's own
    chat flow, which schedules inline via _execute_schedule_proposal)."""
    try:
        result = _schedule_event(req)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date/time.")
    except calendar_client.CalendarWriteError as e:
        raise HTTPException(status_code=502, detail=str(e))

    return {"status": "ok", "id": result["id"], "html_link": result["html_link"]}


class SendEmailRequest(BaseModel):
    to_email: str
    subject: str
    body: str


@app.post("/gmail/send")
def send_gmail_email(req: SendEmailRequest):
    """Sends a real email directly (used by any external caller that already
    has full details - not exercised by Ask Friday's own chat flow, which
    sends inline via _maybe_send_email, only after the user explicitly
    confirms a draft in a later message)."""
    try:
        result = gmail_client.send_email(req.to_email, req.subject, req.body)
    except gmail_client.GmailSendError as e:
        raise HTTPException(status_code=502, detail=str(e))

    return {"status": "ok", "id": result["id"]}


@app.post("/webhooks/fathom")
async def fathom_webhook(request: Request):
    """Fathom's "new-meeting-content-ready" event. Verifies the Svix-style
    signature before trusting anything in the payload; a malformed body, an
    unusable payload (no recording_id), or a storage failure all return a
    response Fathom won't endlessly retry, rather than a 5xx it retries."""
    raw_body = await request.body()
    webhook_id = request.headers.get("webhook-id", "")
    timestamp = request.headers.get("webhook-timestamp", "")
    signature = request.headers.get("webhook-signature", "")

    if not fathom_client.verify_webhook_signature(webhook_id, timestamp, raw_body, signature):
        raise HTTPException(status_code=401, detail="invalid webhook signature")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="malformed JSON payload")

    meeting = fathom_client.parse_webhook_payload(payload)
    if meeting is None:
        logger.warning("Fathom webhook payload had no usable meeting data.")
        return {"status": "ignored"}

    try:
        meeting_store.upsert_meeting_summary(meeting)
    except Exception as e:
        logger.warning("Failed to store Fathom meeting summary: %s", e)
        raise HTTPException(status_code=502, detail="failed to store meeting summary")

    # recording_id is the de-dup key (see meeting_store.upsert_meeting_summary),
    # so Fathom retrying the same event just re-applies the same row harmlessly.
    return {"status": "ok"}


@app.get("/meeting-summaries")
def meeting_summaries():
    try:
        return {"meetings": meeting_store.list_meeting_summaries()}
    except Exception as e:
        logger.warning("Could not read meeting summaries: %s", e)
        return {"meetings": []}


@app.post("/meeting-summaries/refresh")
def refresh_meeting_summaries():
    """Backfill/manual refresh via Fathom's REST API directly — separate from
    the webhook path. Always 200s with a count; per-meeting storage failures
    are logged and skipped rather than failing the whole refresh."""
    meetings = fathom_client.list_meetings(limit=50)
    stored = 0
    for m in meetings:
        try:
            meeting_store.upsert_meeting_summary(m)
            stored += 1
        except Exception as e:
            logger.warning("Failed to store meeting %s: %s", m.get("recording_id"), e)
    return {"status": "ok", "fetched": len(meetings), "stored": stored}


class ActionItemDueDateRequest(BaseModel):
    due_date: str | None = None  # "YYYY-MM-DD", or null to clear it


@app.patch("/meeting-summaries/{recording_id}/action-items/{index}")
def set_action_item_due_date(recording_id: str, index: int, req: ActionItemDueDateRequest):
    """Sets (or clears) the CEO's own manually-tracked due date for one
    action item. Fathom never provides a due date itself (see
    fathom_client.py) - this is the only source of truth for it, and it
    survives future Fathom re-syncs (see meeting_store.upsert_meeting_summary)."""
    ok = meeting_store.update_action_item_due_date(recording_id, index, req.due_date)
    if not ok:
        raise HTTPException(status_code=404, detail="Action item not found.")
    return {"status": "ok"}


@app.get("/gmail/urgent")
def gmail_urgent():
    try:
        return {"emails": gmail_client.get_cached_urgent_emails()}
    except Exception as e:
        logger.warning("Could not read urgent emails: %s", e)
        return {"emails": []}


@app.post("/gmail/refresh")
def gmail_refresh():
    """Forces a fresh Gmail fetch + urgency-classification pass, bypassing the
    cache (see gmail_client.py)."""
    emails = gmail_client.refresh_urgent_emails()
    return {"status": "ok", "count": len(emails)}


@app.get("/industry-updates")
def industry_updates():
    try:
        by_category = industry_store.list_top_industry_updates(per_category=2)
        return {
            "industry_updates": by_category.get("industry", []),
            "competitor_moves": by_category.get("competitor", []),
        }
    except Exception as e:
        logger.warning("Could not read industry updates: %s", e)
        return {"industry_updates": [], "competitor_moves": []}


@app.post("/industry-updates/refresh")
def refresh_industry_updates(request: Request):
    """Fetches from Tavily, LLM-filters for relevance, and stores the result —
    called by a scheduled GitHub Actions cron rather than a user, hence the
    shared-secret header check (this write endpoint has no other auth)."""
    secret = request.headers.get("x-refresh-secret", "")
    if not INDUSTRY_UPDATES_REFRESH_SECRET or secret != INDUSTRY_UPDATES_REFRESH_SECRET:
        raise HTTPException(status_code=401, detail="invalid or missing refresh secret")

    today = now().date()
    raw_items = industry_client.fetch_recent_updates(today)
    relevant = classify_updates(raw_items)

    stored = industry_store.upsert_industry_updates_batch(relevant)

    return {"status": "ok", "fetched": len(raw_items), "relevant": len(relevant), "stored": stored}


REVENUE_TARGET_SETTING_KEY = "monthly_revenue_target"
DEFAULT_MONTHLY_REVENUE_TARGET = 50000.0


def _get_revenue_target() -> float:
    """Reads the configured monthly revenue target (see PATCH /settings/
    revenue-target), falling back to DEFAULT_MONTHLY_REVENUE_TARGET if it was
    never set or the DB isn't reachable — a missing target shouldn't break
    the whole CRM overview."""
    try:
        raw = db.get_setting(REVENUE_TARGET_SETTING_KEY, str(DEFAULT_MONTHLY_REVENUE_TARGET))
        return float(raw)
    except Exception as e:
        logger.warning("Could not read revenue target setting: %s", e)
        return DEFAULT_MONTHLY_REVENUE_TARGET


LEADS_PRIOR_PERIOD_SETTING_KEY = "leads_prior_period_count"


def _get_leads_prior_period() -> int | None:
    """Reads the CEO-entered "leads in the prior period" baseline (see PATCH
    /settings/leads-prior-period). Unlike the revenue target, this has no
    sensible default — Pipedrive's Leads Inbox only reflects leads that
    still exist right now (deleted/converted ones are gone from /leads
    entirely), so without this manually-recorded figure the prior-period
    comparison is left undefined (None) rather than computed from an
    undercounted live read. See crm_metrics.build_qualified_leads."""
    try:
        raw = db.get_setting(LEADS_PRIOR_PERIOD_SETTING_KEY)
        return int(raw) if raw is not None else None
    except Exception as e:
        logger.warning("Could not read leads prior-period setting: %s", e)
        return None


@app.get("/crm/overview")
def crm_overview(
    range: str = "month",
    start: str | None = None,
    end: str | None = None,
    trend_period: str = "30d",
):
    """range: today|week|month|quarter|year|custom (custom requires start/end
    as YYYY-MM-DD). trend_period (for the revenue trend chart only):
    7d|30d|90d|quarter|year. See crm_metrics.build_overview for exactly how
    each field is derived from Pipedrive."""
    try:
        return crm_metrics.build_overview(
            range, start, end, trend_period, now().date(), _get_revenue_target(), _get_leads_prior_period()
        )
    except Exception as e:
        logger.warning("Could not build CRM overview: %s", e)
        return {"configured": crm_metrics.pd.is_configured(), "message": "Failed to build CRM overview.", "error": str(e)}


class RevenueTargetRequest(BaseModel):
    target: float


@app.get("/settings/revenue-target")
def get_revenue_target():
    return {"target": _get_revenue_target()}


@app.patch("/settings/revenue-target")
def set_revenue_target(req: RevenueTargetRequest):
    if req.target < 0:
        raise HTTPException(status_code=400, detail="target must be >= 0")
    db.set_setting(REVENUE_TARGET_SETTING_KEY, str(req.target))
    return {"status": "ok", "target": req.target}


class LeadsPriorPeriodRequest(BaseModel):
    count: int


@app.get("/settings/leads-prior-period")
def get_leads_prior_period():
    return {"count": _get_leads_prior_period()}


@app.patch("/settings/leads-prior-period")
def set_leads_prior_period(req: LeadsPriorPeriodRequest):
    if req.count < 0:
        raise HTTPException(status_code=400, detail="count must be >= 0")
    db.set_setting(LEADS_PRIOR_PERIOD_SETTING_KEY, str(req.count))
    return {"status": "ok", "count": req.count}


@app.delete("/settings/leads-prior-period")
def clear_leads_prior_period():
    """Resets the baseline back to unset (None) — e.g. after switching CRM
    sources invalidates a previously-recorded count from the old source."""
    db.delete_setting(LEADS_PRIOR_PERIOD_SETTING_KEY)
    return {"status": "ok", "count": None}


_SCHEDULE_PROPOSAL_RE = re.compile(r"```schedule-proposal\s*\n(.*?)\n```", re.DOTALL)


def _friendly_when(start: datetime) -> str:
    # %-I isn't portable to Windows' strftime; build it manually instead.
    hour12 = start.hour % 12 or 12
    minute = f"{start.minute:02d}"
    period = "AM" if start.hour < 12 else "PM"
    return f"{start.strftime('%a, %d %b %Y')} at {hour12}:{minute} {period}"


def _execute_schedule_proposal(answer: str) -> tuple[str | None, ScheduledMeeting | None]:
    """If `answer` contains a complete schedule-proposal block (see
    ANALYST_HEADER in context_loader.py), creates the real Google Calendar
    event right away. Returns (replacement_text, scheduled):
      - (None, None): no block found — caller leaves `answer` untouched.
      - (text, None): a block was found but scheduling failed — `text` is a
        plain explanation, nothing was created.
      - (text, scheduled): success — `text` is the deterministic confirmation
        to show, `scheduled` is the exact {title, date, time} the frontend
        needs to highlight that meeting on the Calendar card (it can't
        reliably re-derive this from the human-friendly confirmation text).

    This is the founder's own explicit choice: schedule immediately, no
    draft/confirm step (see main.py's module docstring). The confirmation
    text is generated here, not by the LLM, so it's always accurate to what
    actually got created rather than whatever the model happened to write."""
    match = _SCHEDULE_PROPOSAL_RE.search(answer)
    if not match:
        return None, None

    try:
        data = json.loads(match.group(1))
        req = ScheduleEventRequest(**data)
    except Exception as e:
        logger.warning("Could not parse the agent's schedule-proposal block: %s", e)
        return None, None

    try:
        result = _schedule_event(req)
    except ValueError:
        return f"I couldn't schedule **{req.title}** — the date/time wasn't valid. Could you try again?", None
    except calendar_client.CalendarWriteError as e:
        return f"I tried to schedule **{req.title}** but it didn't go through: {e}", None

    when = _friendly_when(result["start"])
    attendee_note = f" with {', '.join(req.attendees)}" if req.attendees else ""
    confirmation = (
        f"✅ Meeting scheduled: **{req.title}**, {when} ({req.duration_minutes} min){attendee_note}. "
        f"[View on Google Calendar]({result['html_link']})"
    )
    return confirmation, ScheduledMeeting(title=req.title, date=req.date, time=req.time)


# ---------------------------------------------------------------------------
# EMAIL DRAFTING — the Analyst agent drafts (see ANALYST_HEADER's "Drafting
# emails" section), the user reviews and explicitly confirms in a LATER
# message ("yes, send it" / "confirm") before anything actually sends. Unlike
# scheduling, this is deliberately NOT immediate: requirements 4/5/8 (voice
# email drafting spec) call for an explicit confirm step, so sending only
# ever happens from _maybe_send_email below, never from the drafting turn
# itself, and never from the LLM's own text.
# ---------------------------------------------------------------------------

_EMAIL_DRAFT_RE = re.compile(r"```email-draft\s*\n(.*?)\n```", re.DOTALL)

# Anchored to the START of the message (^) — a reply must OPEN with a clear
# yes/no, not just contain the word somewhere ("no meetings today" must not
# trigger a cancel). Deliberately NOT anchored to the end ($) too: real
# confirmations are rarely just the bare word ("yes, send it", "yeah go
# ahead", "Confirm." are all common phrasings) — trailing words are fine as
# long as the message doesn't also look like an edit request (see
# _EDIT_INTENT_RE), which is handled as a redraft instead, falling through to
# the normal agent flow.
_SEND_CONFIRM_RE = re.compile(
    r"^\s*(yes|yeah|yep|yup|sure|confirm(?:ed)?|correct|looks good|that'?s (?:right|correct|fine|good)|"
    r"send it|go ahead|do it|please send|send(?: it)?(?: now)?|ok(?:ay)?)\b",
    re.IGNORECASE,
)
_SEND_CANCEL_RE = re.compile(
    r"^\s*(no|nope|nah|cancel|don'?t send|stop|hold on|wait|not yet|never ?mind)\b",
    re.IGNORECASE,
)
# If a "yes"-shaped reply also carries an edit instruction ("yes but change
# the subject"), treat it as a redraft request, not a plain confirmation —
# sending the ORIGINAL unedited draft in that case would be wrong.
_EDIT_INTENT_RE = re.compile(
    r"\b(but|change|edit|update|instead|actually|wait|also|add|remove|make it)\b", re.IGNORECASE
)


def _extract_email_draft(text: str) -> dict | None:
    match = _EMAIL_DRAFT_RE.search(text)
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except Exception:
        return None
    if not (data.get("to_email") and data.get("subject") and data.get("body")):
        return None
    return data


def _pending_email_draft(history: list[dict] | None) -> dict | None:
    """The most recent email-draft block, but ONLY if it was the very last
    thing Friday said — so a yes/no always applies to the draft just shown,
    never a stray one from earlier in the conversation."""
    if not history:
        return None
    last = history[-1]
    if last.get("role") != "friday":
        return None
    return _extract_email_draft(last.get("text") or "")


def _maybe_send_email(question: str, history: list[dict] | None) -> str | None:
    """If the immediately preceding Friday turn was an email draft awaiting
    confirmation and `question` is a clear yes/no to it, handles it
    deterministically (send or cancel) without involving the LLM at all —
    the draft's exact recipient/subject/body comes straight from history,
    never re-generated by the model on the confirm turn, so there's no risk
    of it drifting from what the user actually reviewed. Returns None for
    anything else (a redraft/edit request, an unrelated question, or no
    pending draft at all), so the caller falls through to the normal agent
    flow — editing a draft works naturally since the model still sees it in
    conversation history."""
    draft = _pending_email_draft(history)
    if draft is None:
        return None

    trimmed = question.strip()
    if _SEND_CONFIRM_RE.match(trimmed) and not _EDIT_INTENT_RE.search(trimmed):
        try:
            gmail_client.send_email(draft["to_email"], draft["subject"], draft["body"])
        except gmail_client.GmailSendError as e:
            return f"I tried to send that email but it didn't go through: {e}"
        who = draft.get("to_name") or draft["to_email"]
        return f"✅ Email sent to {who}: \"{draft['subject']}\"."

    if _SEND_CANCEL_RE.match(trimmed):
        return "Okay, I won't send it. Let me know if you'd like to change anything in the draft."

    return None


@app.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question must not be empty")

    history = [t.model_dump() for t in payload.history] if payload.history else None

    email_reply = _maybe_send_email(question, history)
    if email_reply is not None:
        return AskResponse(answer=email_reply, agent="analyst")

    agent, system_prompt = _route(question, history)
    try:
        answer = ask_friday(system_prompt, question, history=history)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM call failed: {e}")

    auto, scheduled = _execute_schedule_proposal(answer)
    if auto is not None:
        answer = auto
    return AskResponse(answer=answer, agent=agent, scheduled=scheduled)


@app.post("/ask/stream")
def ask_stream(payload: AskRequest):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question must not be empty")

    history = [t.model_dump() for t in payload.history] if payload.history else None

    def event_stream():
        email_reply = _maybe_send_email(question, history)
        if email_reply is not None:
            yield f"data: {json.dumps({'agent': 'analyst'})}\n\n"
            yield f"data: {json.dumps({'delta': email_reply})}\n\n"
            yield "data: [DONE]\n\n"
            return

        agent, system_prompt = _route(question, history)
        yield f"data: {json.dumps({'agent': agent})}\n\n"
        full = ""
        withheld: list[str] = []
        # A schedule-proposal reply is ONLY a bare fenced block (see
        # ANALYST_HEADER) - nothing else in this app streams a reply that
        # opens with a code fence, so that's a safe signal to stop
        # forwarding chunks live and wait for the whole thing, rather than
        # ever showing the user raw JSON mid-stream.
        withholding = False
        try:
            for chunk in ask_friday_stream(system_prompt, question, history=history):
                full += chunk
                if not withholding and full.lstrip().startswith("```"):
                    withholding = True
                if withholding:
                    withheld.append(chunk)
                else:
                    yield f"data: {json.dumps({'delta': chunk})}\n\n"

            if withholding:
                auto, scheduled = _execute_schedule_proposal(full)
                if auto is not None:
                    yield f"data: {json.dumps({'delta': auto})}\n\n"
                    if scheduled is not None:
                        yield f"data: {json.dumps({'scheduled': scheduled.model_dump()})}\n\n"
                else:
                    for w in withheld:
                        yield f"data: {json.dumps({'delta': w})}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': f'LLM call failed: {e}'})}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class SpeakRequest(BaseModel):
    text: str


@app.post("/speak")
async def speak(payload: SpeakRequest):
    """Text -> spoken MP3 (ElevenLabs), streamed. The frontend sends one sentence at a
    time as a reply generates and plays the clips back-to-back, so speech starts a
    sentence or two in rather than after the whole answer. Key stays server-side."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="text must not be empty")

    chunks = synthesize_stream(text)
    try:
        first = await chunks.__anext__()  # forces auth/quota errors out before streaming
    except RuntimeError as e:  # no key configured
        raise HTTPException(status_code=503, detail=str(e))
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"TTS provider error: {str(e)[:200]}")
    except StopAsyncIteration:
        first = b""
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"TTS failed: {e}")

    async def body():
        yield first
        async for c in chunks:
            yield c

    return StreamingResponse(body(), media_type="audio/mpeg")


@app.get("/daily-brief", response_model=AskResponse)
def daily_brief():
    system_prompt = build_system_prompt()  # alias for build_analyst_system_prompt
    try:
        answer = ask_friday(system_prompt, DAILY_BRIEF_PROMPT)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"LLM call failed: {e}")
    return AskResponse(answer=answer, agent="analyst")


# ---------------------------------------------------------------------------
# Proposal generator. /proposals/analyse picks which optional sections apply
# (proposal_ai.select_sections); /proposals/generate sorts the notes into scope
# decisions, drafts every confirmed section, then runs it through two internal
# review -> fix rounds (proposal_ai.generate_sections). "terms" is inserted word
# for word from the brain (proposal_brain.terms_and_conditions_text) and never
# passed through the AI. See backend/proposal_brain/ for the company knowledge
# the AI reads, and proposal_docx.py for the Word layout, which the AI never
# touches.
# ---------------------------------------------------------------------------


class ProposalInput(BaseModel):
    client_name: str
    client_contact: str
    meeting_notes: str
    # Optional extra context beyond the meeting notes (e.g. a price already agreed,
    # a detail from a separate call) — same brain/notes/additional-info inputs feed
    # both the section-check step and the writing step.
    additional_info: str | None = None


class ProposalSection(BaseModel):
    key: str
    title: str
    custom: bool = False


class ProposalGenerateRequest(ProposalInput):
    sections: list[ProposalSection]


def _require_proposal_inputs(req: ProposalInput) -> None:
    if not (req.client_name.strip() and req.client_contact.strip() and req.meeting_notes.strip()):
        raise HTTPException(status_code=400, detail="Client name, client contact and meeting notes are all required.")


@app.post("/proposals/analyse")
def proposals_analyse(req: ProposalInput):
    _require_proposal_inputs(req)
    try:
        included_optional = set(
            proposal_ai.select_sections(
                req.client_name.strip(), req.client_contact.strip(), req.meeting_notes.strip(),
                (req.additional_info or "").strip(),
            )
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not analyse the meeting notes: {e}")

    sections = [
        {"key": row["key"], "title": row["title"], "custom": False}
        for row in proposal_brain.load_sections()
        # "cover" isn't a pickable section — proposal_docx.py always builds it.
        if row["key"] != "cover" and (row["core"] or row["key"] in included_optional)
    ]
    return {"sections": sections}


@app.post("/proposals/generate")
def proposals_generate(req: ProposalGenerateRequest):
    _require_proposal_inputs(req)
    if not req.sections:
        raise HTTPException(status_code=400, detail="Select at least one section.")

    client_name = req.client_name.strip()
    client_contact = req.client_contact.strip()
    meeting_notes = req.meeting_notes.strip()
    additional_info = (req.additional_info or "").strip()

    # "terms" and "signatures" are built deterministically (never through the AI —
    # see proposal_brain.terms_and_conditions_text and proposal_docx._add_signature_block).
    # "project_team" still needs the AI (names/roles come from the notes), but as
    # structured rows for a real table, not prose — see proposal_ai.generate_sections.
    is_terms = lambda s: s.key == "terms" and not s.custom  # noqa: E731
    is_signatures = lambda s: s.key == "signatures" and not s.custom  # noqa: E731
    is_team = lambda s: s.key == "project_team" and not s.custom  # noqa: E731
    ai_sections = [s.model_dump() for s in req.sections if not is_terms(s) and not is_signatures(s)]

    written: dict[str, str] = {}
    team_rows: list[dict] = []
    if ai_sections:
        try:
            written, team_rows = proposal_ai.generate_sections(
                client_name, client_contact, meeting_notes, additional_info, ai_sections
            )
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Could not generate the proposal content: {e}")

    content, needs_input = [], []
    for s in req.sections:
        if is_terms(s):
            body = proposal_brain.terms_and_conditions_text(client_name)
            if TBD in body:
                needs_input.append(s.title)
            content.append({"title": s.title, "body": body})
        elif is_signatures(s):
            content.append({"title": s.title, "signature_block": True})
        elif is_team(s) and team_rows:
            content.append({
                "title": s.title,
                "table": {
                    "header": ["Name", "Role", "Responsibility"],
                    "rows": [[r.get("name", ""), r.get("role", ""), r.get("responsibility", "")] for r in team_rows],
                },
            })
        else:
            body = written.get(s.key, TBD)
            if TBD in body:
                needs_input.append(s.title)
            content.append({"title": s.title, "body": body})

    today = now().date()
    docx_bytes = build_proposal_docx(client_name, client_contact, content, today)
    safe_client = re.sub(r"[^A-Za-z0-9 _-]+", "", client_name).strip() or "Client"
    return {
        "filename": f"Proposal - {safe_client} - {today.isoformat()}.docx",
        "needs_input": needs_input,
        "docx_base64": base64.b64encode(docx_bytes).decode("ascii"),
    }
