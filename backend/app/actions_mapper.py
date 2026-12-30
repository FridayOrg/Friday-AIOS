"""Runs the Playbook rules (playbook.py) over every live, currently-open HubSpot
deal to produce Actions (tab 40). Real data only — no mock/demo deals are mixed
in here, so Actions/Priorities/Tasks never show a fictional account.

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
up here the next time this runs, with no code change. If HubSpot itself is
unreachable or not configured, this returns no actions at all (plus a warning)
rather than falling back to any mock/demo data.

No contact name is hardcoded here for any of these — matching against live
Meeting/Calendar/Email data is done by account name alone
(playbook._mentions), since HubSpot has no contact actually associated with
any of these deals to fetch live.
"""

import logging

from .playbook import build_actions, build_all_live_opportunities

logger = logging.getLogger(__name__)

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
    "hubspot": "Could not reach HubSpot just now, so live deals may be missing or out of date. This looks like a temporary HubSpot-side issue — it should resolve on its own; let us know if it persists.",
}


def generate_actions() -> dict:
    opportunities, live_error = build_all_live_opportunities()

    for opp in opportunities:
        account_key = (opp.get("account") or "").strip().lower()
        override = _SUGGESTION_OVERRIDES.get(account_key)
        if override:
            opp["suggestion_override"] = override
        action_override = _ACTION_OVERRIDES.get(account_key)
        if action_override:
            opp["action_override"] = action_override

    if live_error:
        logger.warning("Live HubSpot fetch issue (%s) — no actions to show.", live_error)

    return {
        "actions": build_actions(opportunities, []),
        "warning": _WARNING_MESSAGES.get(live_error),
    }


def main() -> None:
    result = generate_actions()
    print(f"Computed {len(result['actions'])} actions (live, not written to a file); warning={result['warning']!r}")


if __name__ == "__main__":
    main()
