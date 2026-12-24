"""Runs the Playbook rules (playbook.py) over every live HubSpot deal plus
mock-data/opportunities.json (for demo deals that aren't real HubSpot
records) and mock-data/events.json, to produce Actions (tab 40).

generate_actions() is called live by GET /actions in main.py on every request,
so "due today" / "overdue" are always computed against the real current date —
see build_actions()'s use of config.now(). There is no cached/written-to-disk
snapshot anymore: mock-data/generated_actions.json previously played that role
and went stale between manual reruns (see git history), which this replaces.

Can still be run directly (`python -m app.actions_mapper` from backend/) for a
quick manual check — it just prints the count rather than writing a file.

Every OPEN deal in HubSpot is pulled in automatically via
playbook.build_all_live_opportunities() — there is no hand-picked list of
company names to keep up to date; a brand-new deal created in HubSpot shows
up here the next time this runs, with no code change. Demo deals that only
ever existed in mock-data/opportunities.json (never real HubSpot records) are
kept as-is, so the fictional parts of the demo keep working. If a mock
record's account name happens to match a real live deal, the live version
wins and the mock one is dropped, so nothing doubles up.

No contact name is hardcoded here for any of these — matching against live
Meeting/Calendar/Email data is done by account name alone
(playbook._mentions), since HubSpot has no contact actually associated with
any of these deals to fetch live.
"""

import json
import logging

from .config import MOCK_DATA_DIR
from .playbook import build_actions, build_all_live_opportunities

logger = logging.getLogger(__name__)

OPPORTUNITIES_PATH = MOCK_DATA_DIR / "opportunities.json"
EVENTS_PATH = MOCK_DATA_DIR / "events.json"

# account name (lowercased) -> hand-written suggestion text, used verbatim in
# place of the rule's generic phrasing — see playbook._action's
# suggestion_override handling for why this exists per-deal instead of as a
# generic template (some situations read better with specific phrasing, e.g.
# naming who to confirm with first, than any generic sentence could).
_SUGGESTION_OVERRIDES: dict[str, str] = {}

# account name (lowercased) -> hand-written row headline, used in place of
# the rule's generic action text — same "the detailed recommendation is
# specific, so the headline should be too" reasoning as _SUGGESTION_OVERRIDES,
# just for the title instead of the body.
_ACTION_OVERRIDES: dict[str, str] = {}

# Two distinct, user-facing warnings — see build_all_live_opportunities()'s
# docstring for how "config" vs "hubspot" is told apart. Deliberately
# different messages: one is an application-side setup problem (ours to
# fix), the other is HubSpot itself being temporarily unreachable (not ours
# to fix, should clear up on its own).
_WARNING_MESSAGES = {
    "config": "Friday isn't fully connected to HubSpot yet. This is a setup issue on our side — please contact us so we can fix it.",
    "hubspot": "Could not reach HubSpot just now, so some live deals may be missing or out of date. This looks like a temporary HubSpot-side issue — it should resolve on its own; let us know if it persists.",
}


def generate_actions() -> dict:
    mock_opportunities = json.loads(OPPORTUNITIES_PATH.read_text(encoding="utf-8"))
    events = json.loads(EVENTS_PATH.read_text(encoding="utf-8"))
    mock_by_account = {(o.get("account") or "").strip().lower(): o for o in mock_opportunities}

    live_opportunities, live_error = build_all_live_opportunities()

    for live_opp in live_opportunities:
        account_key = (live_opp.get("account") or "").strip().lower()
        mock_record = mock_by_account.get(account_key)
        override = _SUGGESTION_OVERRIDES.get(account_key) or (mock_record or {}).get("suggestion_override")
        if override:
            live_opp["suggestion_override"] = override
        action_override = _ACTION_OVERRIDES.get(account_key) or (mock_record or {}).get("action_override")
        if action_override:
            live_opp["action_override"] = action_override

    live_accounts = {(o.get("account") or "").strip().lower() for o in live_opportunities}
    # Demo deals that are purely mock (not real HubSpot records) stay as-is.
    # A mock record whose account name matches a real live deal is dropped —
    # the live version replaces it rather than showing both.
    opportunities = [o for o in mock_opportunities if (o.get("account") or "").strip().lower() not in live_accounts]
    opportunities += live_opportunities

    if live_error:
        logger.warning("Live HubSpot fetch issue (%s) — showing mock/demo deals only.", live_error)

    return {
        "actions": build_actions(opportunities, events),
        "warning": _WARNING_MESSAGES.get(live_error),
    }


def main() -> None:
    result = generate_actions()
    print(f"Computed {len(result['actions'])} actions (live, not written to a file); warning={result['warning']!r}")


if __name__ == "__main__":
    main()
