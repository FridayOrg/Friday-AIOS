"""On-demand Gmail evidence for one HubSpot deal. Never sent to the recommendation model."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import getaddresses
import re
from urllib.parse import quote, urlsplit

import httpx

from . import gmail_client as gmail, hubspot_client as hubspot

DAYS = 90
_MAX_MESSAGES = 40
_PUBLIC = set("gmail.com googlemail.com yahoo.com outlook.com live.com hotmail.com icloud.com "
              "aol.com me.com msn.com proton.me protonmail.com yahoo.co.uk mail.com example.com".split())
_AUTO = re.compile(r"^(?:automatic reply|auto[ -]?reply|out of (?:the )?office|undeliverable|"
                   r"delivery status notification|mail delivery (?:failed|failure)|accepted:|declined:|"
                   r"tentative:|invitation:|updated invitation:)", re.I)
_EMAIL = re.compile(r"[\w.+%'-]+@[\w.-]+\.[a-z]{2,}", re.I)
_GENERIC = {"unnamed company", "untitled deal", "new deal", "proposal", "renewal", "follow up",
            "follow-up", "demo", "test", "meeting", "contract", "project"}


def _deal(deal_id):
    """Fetch all directly linked contacts, including contacts outside lead lifecycle stages."""
    headers = hubspot._headers()
    base = hubspot._BASE_URL + "/crm/v3/objects/"
    response = hubspot._client.get(base + "deals/" + deal_id, headers=headers,
                                   params={"properties": "dealname", "associations": "contacts,companies"})
    response.raise_for_status()
    deal = response.json()

    def related(kind, fields):
        association = deal.get("associations", {}).get(kind, {})
        ids = sorted({str(row["id"]) for row in association.get("results", [])})
        if association.get("paging", {}).get("next"):
            raise ValueError("Incomplete associations")
        rows = []
        for i in range(0, len(ids), 100):
            inputs = [{"id": value} for value in ids[i:i + 100]]
            result = hubspot._client.post(base + kind + "/batch/read", headers=headers,
                                          json={"inputs": inputs, "properties": fields})
            result.raise_for_status()
            data = result.json()
            if data.get("errors") or data.get("numErrors"):
                raise ValueError("Incomplete CRM data")
            rows.extend(row["properties"] for row in data["results"])
        return rows

    companies = related("companies", ["name", "domain"])
    contacts = related("contacts", ["email", "hs_additional_emails"])
    return {
        "deal": deal["properties"].get("dealname"),
        "companies": [c.get("name") for c in companies],
        "domains": [c.get("domain") for c in companies],
        "contacts": [addr for c in contacts for field in ("email", "hs_additional_emails")
                     for addr in (c.get(field) or "").split(";")],
    }


def _phrase(value):
    text = " ".join(re.sub(r'["{}()\\:]', " ", value or "").split()).casefold()
    return text if 2 <= len(text) <= 160 and text not in _GENERIC else ""


def _criteria(deal, mailbox):
    contacts = {s.strip().lower() for s in deal["contacts"] if _EMAIL.fullmatch(s.strip())}
    contacts.discard(mailbox)
    own_domain = mailbox.split("@")[-1]
    domains = set()
    for raw in deal["domains"]:
        host = urlsplit("//" + (raw or "").lower().split("://")[-1]).hostname or ""
        host = host.removeprefix("www.")
        if re.fullmatch(r"[\w.-]+\.[a-z]{2,}", host) and host not in _PUBLIC and host != own_domain:
            domains.add(host)
    return contacts, domains, {s for s in map(_phrase, deal["companies"]) if s}, _phrase(deal["deal"])


def _queries(criteria):
    contacts, domains, names, title = criteria
    terms = [f'"{s}"' for s in sorted(names | {title}) if s]
    for address in sorted(contacts) + ["@" + d for d in sorted(domains)]:
        terms.extend(f'{field}:"{address}"' for field in ("from", "to", "cc"))
    # Keep long lists of associated contacts within the URL size limit.
    for i in range(0, len(terms), 18):
        yield f"newer_than:{DAYS}d -in:drafts " + "{" + " ".join(terms[i:i + 18]) + "}"


def _contains(phrase, text):
    return bool(phrase and re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text))


def _candidate(raw, criteria, mailbox, cutoff):
    labels = set(raw.get("labelIds", []))
    if labels & {"DRAFT", "TRASH", "SPAM", "CHAT"}:
        return None
    sent = "SENT" in labels
    payload = raw.get("payload") or {}
    headers = payload.get("headers", [])
    def header(key):
        return (gmail._header(headers, key) or "").strip()

    sender, subject = header("From"), header("Subject")
    recipients = ", ".join(s for s in [header("To"), header("Cc")] if s)
    if (_AUTO.match(subject) or re.search(r"(?:no[._ -]?reply|do[._ -]?not[._ -]?reply|mailer-daemon|postmaster)[^@\s<>]*@", sender, re.I)
            or header("Auto-Submitted").lower() not in ("", "no")
            or header("Precedence").lower() in ("bulk", "list", "junk")
            or header("X-Autoreply") or header("X-Autorespond")):
        return None
    stamp = datetime.fromtimestamp(int(raw["internalDate"]) / 1000, timezone.utc)
    if stamp < cutoff:
        return None
    peers = {addr.lower() for _, addr in getaddresses([recipients if sent else sender]) if addr}
    peers.discard(mailbox)
    contacts, domains, companies, title = criteria
    body = gmail._extract_plain_text(payload) or raw.get("snippet", "")
    body = gmail._QUOTE_CHAIN_RE.split(body, maxsplit=1)[0]
    normalized = " ".join(body.casefold().split())
    subj = " ".join(subject.casefold().split())
    matches = [
        (bool(contacts & peers), "HubSpot contact"),
        (_contains(title, subj), "Deal in subject"),
        (any(_contains(s, subj) for s in companies), "Company in subject"),
        (any(addr.endswith("@" + domain) or addr.endswith("." + domain)
             for domain in domains for addr in peers), "Company domain"),
        (_contains(title, normalized), "Deal in message"),
        (any(_contains(s, normalized) for s in companies), "Company in message"),
    ]
    reasons = [label for ok, label in matches if ok]
    if not reasons:
        return None
    # Prefer direct evidence to incidental body mentions, then newest in that tier.
    direct = any(ok for ok, _ in matches[:4])
    thread = quote(raw.get("threadId") or raw["id"], safe="")
    return (direct, stamp, len(reasons)), {
        "subject": subject or "(no subject)", "sender": sender, "recipient": recipients,
        "timestamp": stamp.isoformat(), "direction": "Outgoing" if sent else "Incoming",
        "snippet": gmail._summarize_body(body, max_chars=200), "reason": reasons[0],
        "url": f"https://mail.google.com/mail/?authuser={quote(mailbox, safe='')}#all/{thread}",
    }


def _search(client, deal):
    def get(path, **params):
        response = client.get(path, params=params)
        response.raise_for_status()
        # An empty partial response can be 204 when Gmail omits the messages field.
        if path == "messages" and response.status_code == 204:
            return {}
        return response.json()

    mailbox = get("profile", fields="emailAddress")["emailAddress"].lower()
    criteria = _criteria(deal, mailbox)
    queries = list(_queries(criteria))
    if not queries:
        return {"status": "insufficient_data"}
    cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS)
    ids = {}
    truncated = False
    for query in queries:
        page = get("messages", q=query, maxResults=_MAX_MESSAGES, fields="messages/id,nextPageToken,resultSizeEstimate")
        ids.update(dict.fromkeys(m["id"] for m in page.get("messages", [])))
        truncated |= bool(page.get("nextPageToken"))

    def fetch(mid):
        try:
            raw = get("messages/" + quote(mid, safe=""), format="full",
                      fields="id,threadId,labelIds,internalDate,snippet,payload")
            return _candidate(raw, criteria, mailbox, cutoff)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
            return None

    best = None
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i in range(0, len(ids), 8):
            for match in pool.map(fetch, list(ids)[i:i + 8]):
                if match and (best is None or match[0] > best[0]):
                    best = match
            if best and best[0][0] and len(queries) == 1:
                break
    if best:
        return {"status": "matched", "email": best[1]}
    return {"status": "limited" if truncated else "empty"}


def signal(deal_id):
    if not re.fullmatch(r"[0-9]+", deal_id):
        return {"status": "insufficient_data"}
    try:
        token = gmail._access_token()
        if not token:
            return {"status": "disconnected"}
    except Exception:
        return {"status": "unavailable"}
    try:
        deal = _deal(deal_id)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return {"status": "crm_error"}
    try:
        with httpx.Client(base_url=gmail._API_BASE + "/", timeout=12,
                          headers={"Authorization": "Bearer " + token}) as client:
            return _search(client, deal)
    except httpx.HTTPStatusError as exc:
        return {"status": "disconnected" if exc.response.status_code == 401 else "unavailable"}
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return {"status": "unavailable"}
