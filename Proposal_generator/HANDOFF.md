# Proposal Generator — context handoff

Written for a fresh Claude Code session picking this up after context ran out on the
original one. Read this first, then open the files it points to — don't re-derive
the design from scratch.

**Current git state:** everything described below is already committed on
`development`, as of commit `8c9e40f` ("...add Proposal Generator (admin-only)"),
with a follow-up `05ad2b3`. Check `git log` / `git status` for anything newer before
assuming this doc is still accurate.

## What it is

An internal tool for SharePoint Designs (SPD — Ram's company) that turns a pasted
meeting-notes summary into a complete, formatted sales proposal in Word format,
grounded in a stored "company brain" (SPD's products, pricing, standard terms, team)
and the meeting notes. It must never invent a fact SPD didn't actually say or the
client didn't actually agree to.

Admin-only. Guest-login users (the CEO's demo contacts) don't see this tab at all —
see "Access control" below.

## File map

- `backend/app/proposal_ai.py` — all the AI calls and the logic that checks their
  output. This is where almost all of the hard-won design lives; read it in full
  before changing anything.
- `backend/app/proposal_brain.py` — loads `backend/proposal_brain/*.md` into prompts;
  defines the `TBD` and `CONFIRM` sentinel strings; parses `sections.md` into
  structured rows; builds the Terms & Conditions text deterministically; reads SPD's
  signatory and proposal-validity-period straight from the brain files (not
  hardcoded — see "Hard-won lessons" below).
- `backend/app/proposal_docx.py` — the Word document builder. All layout/design
  (fonts, colours, header/footer, tables, the red/orange marker colouring) lives
  here. The AI never touches this file — it only produces structured content that
  this file renders.
- `backend/app/main.py` — routes `/proposals/analyse` and `/proposals/generate`
  (search for "Proposal generator" to find the block). Thin: no business logic of
  its own, just wires the pieces together and builds the final docx.
- `backend/proposal_brain/*.md` — the actual company knowledge: `company.md`,
  `products.md`, `pricing.md`, `standard_text.md` (the 17 Terms & Conditions clauses,
  word for word), `references.md`, `sections.md` (master list of every section a
  proposal can contain, Core vs Optional, with per-section guidance), `README.md`.
- `backend/proposal_tests/run_checks.py` — a generic test harness: feeds a saved
  meeting-notes test case through the real pipeline N times and checks the Word
  output against expectations in a `case.json` (banned phrases, scope contents,
  investment contents, etc.). **The sample Mitco test case that exercised this is
  gone** (it lived in an uncommitted "Not to commit" folder that no longer exists).
  To use this script again, recreate a `<cases_dir>/<name>/notes.txt` +
  `<name>/case.json` pair — see the script's docstring for the exact format.
- `frontend/app/proposals/page.tsx` — the three-screen UI (Details → Sections →
  Download).
- `frontend/app/api/proposals/{analyse,generate}/route.ts` + `proxy.ts` — thin
  server-side proxies to the FastAPI backend.

## The pipeline (proposal_ai.py `generate_sections()`)

1. **`select_sections`** — one AI call decides which *optional* sections apply
   (Core sections always run).
2. **`build_scope_decisions`** — one AI call reads the notes and classifies every
   item it mentions as `agreed` (real, committed deliverable) / `open` (discussed but
   not agreed) / `spd_action` (SPD's own follow-up task) / `other_client` (an example
   from a different client — discarded). Every item must carry a word-for-word quote
   from the notes as evidence; **code** (`_evidence_in_source`, fuzzy-matched via
   `difflib.SequenceMatcher`) verifies that quote actually exists before keeping the
   item. This is the single most important mechanism in the whole system — see
   "Hard-won lessons" for why.
3. **`_draft`** — one AI call writes every AI-authored section, given the scope
   decisions as a hard constraint.
4. **Review → fix, twice** (`REVIEW_ROUNDS = 2`) — a separate AI call
   (`_review`, different system prompt, explicitly told it didn't write the draft)
   audits every claim against notes-first-then-brain and reports issues; `_fix`
   revises only what's flagged. Runs twice. **If issues remain after round 2, they
   are only logged server-side — nothing surfaces to the UI or the API response.**
5. **Code builds, not the AI, for four sections**: Scope, Investment, Open items,
   Next-steps-from-SPD (`_code_built_sections`, `build_investment`). The AI cannot
   write these directly — it can only influence them indirectly via the scope
   decisions and (for Investment) a dedicated pricing lookup call whose output is
   also evidence-checked (`_price_cell`).
6. **Terms & Conditions and Acceptance/Signatures are never AI-written at all** —
   `proposal_brain.terms_and_conditions_text()` inserts the 17 standard clauses word
   for word; the signature block is built directly in `proposal_docx.py`.

## Hard-won lessons (don't rediscover these the expensive way)

- **Prompt-only instructions are never 100% reliable.** Every "don't do X" rule we
  tried, no matter how forcefully worded, failed some non-trivial fraction of runs.
  The fix that actually worked was moving the guarantee into code: evidence-checked
  scope decisions, code-built Scope/Investment/Open-items/Next-steps, regex-based
  lint checks (`BANNED_PHRASES`, `_offices_attribution_re`, `_FALSE_ATTACHMENT_RE`,
  `_PLACEHOLDER_SENTENCE_RE`) that get fed back into the fix loop automatically. If
  you're asked to fix "the AI keeps doing X," reach for a code-level check before a
  longer prompt paragraph.
- **Never put a concrete example sentence in a system prompt for something that's
  supposed to vary per case.** We did this once (an example phrase for how to
  describe an unconfirmed item) and the model copied it verbatim into unrelated
  proposals regardless of whether it fit. Fixed phrases are fine *only* when the
  replacement is genuinely always the same (e.g. the banned-phrase substitutions).
- **Don't hardcode anything the brain already states.** `proposal_docx.py` used to
  hardcode SPD's signatory name and the proposal validity period; both now parse
  live from `company.md` / `standard_text.md` via `proposal_brain.spd_signatory()`
  and `proposal_brain.validity_days()`, so there's one source of truth.
- **Brain content under one product's heading must not bleed into another
  product's description** — we hit a real bug where "Microsoft 365 security groups"
  (true, but documented only under the Sangha product in `products.md`) got used to
  describe DocVault. Worth checking for again if a multi-product deal shows up.
- **A "next step" that just restates producing this very document is nonsense** —
  `_SELF_PROPOSAL_RE` filters those out of SPD's next-steps list in code.
- **Test by generating the same notes 3+ times, not once.** Gemini's output varies
  run to run; a fix that looks solid on one generation can still fail 1-in-3. The
  `run_checks.py` harness exists specifically so this doesn't have to be eyeballed
  by hand every time.

## Access control (as of the most recent change)

Two cookie-based roles, demo-only auth (see `frontend/middleware.ts` for the
disclaimer — not real security). Admin sees everything, including Proposal
Generator. Guest sees the real app everywhere **except** Proposal Generator, which
is entirely absent from their nav (not shown locked — just not there). See
`frontend/lib/auth.ts` (`isGuestBlocked`), `frontend/middleware.ts`,
`frontend/components/TopNav.tsx` (`navItemsFor`). The old "guest can only reach
Proposal Generator, everything else locked" model and its `/locked` placeholder page
are gone — don't resurrect them without checking this is still wanted; the CEO
explicitly reversed this once already (guests are allowed to see the normal app for
demo purposes, just not this still-in-testing feature).

## Known gaps, not yet fixed (full list given in chat; condensed here)

Roughly in order of how much they matter:

1. **No server-side admin check on the FastAPI routes themselves** — `/proposals/*`
   on the backend trusts whoever calls it; the admin/guest split is enforced only by
   the Next.js middleware in front of it. If the backend is ever reachable directly,
   this is bypassed entirely.
2. **No defense against prompt injection in free-text sections.** The evidence-quote
   mechanism protects scope/pricing; it does not protect prose sections like
   Executive Summary from notes crafted to look like instructions.
3. **Evidence-matching is textual, not semantic** — a real quote can still be
   misapplied to the wrong conclusion; the reviewer re-checking it can make the same
   mistake.
4. **Unresolved review issues after round 2 are silent** — logged, never surfaced.
5. **No code-level filter keeps the client's own name out of the Project Team
   table** — prompt-instruction only, same fragility class as everything else that
   isn't code-enforced.
6. **TBD/CONFIRM marker colouring depends on exact string match** — any wording
   drift from the model means that instance silently isn't flagged.
7. No input length cap on meeting notes/additional info, no output-token cap, no
   rate limiting on the ~7-LLM-call pipeline.
8. Raw exception text goes back to the client in HTTP error details.
9. Near-duplicate scope items aren't merged (exact string match only).
10. No audit trail — nothing generated is stored anywhere.
11. The full brain (including pricing) goes to Gemini on every one of the 5+ calls,
    regardless of relevance.
12. No backend-side guard against a crafted request colliding a custom section's key
    with a reserved code-built key (`scope`/`investment`/etc.) — not reachable via
    the normal UI (which always prefixes custom keys with `custom_`), only via a
    direct API call.

## Standing instructions from the user (Ram's colleague, building this for him)

- **Never commit or push without being explicitly told to**, even though in this
  instance the work already made it into git via another path outside this chat —
  don't take that as blanket permission going forward.
- Brain data must stay backend-only, never sent to the browser beyond section
  titles.
- The AI must never touch deterministic/legal sections (Terms, Signatures).
- Gaps get the exact phrase `[To be determined per client]` (never guessed), brain
  defaults get `(to be confirmed)` appended — both are real constants, see
  `proposal_brain.TBD` / `proposal_brain.CONFIRM`.
- Changes typically go through: implement → restart the local backend cleanly (kill
  the old uvicorn process fully, including its reloader child, before starting a new
  one — stale processes serving old code have bitten us more than once) → verify →
  report back in plain language, no jargon, concise.
