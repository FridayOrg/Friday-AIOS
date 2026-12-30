# Friday | Application walkthrough and recommendation rules

## Opening for the call

“Friday is a chief of staff for a founder. The Dashboard gives us a quick business overview. CRM explains the sales numbers. Tasks tells us which deals need attention and why. Goals and Company give Friday our business context. We can also ask Friday for a brief, draft an email or schedule a meeting.”

**Explain the data split first.** In this build, the four Daily Brief numbers and CRM charts use demonstration records. The priority cards and Tasks start with open HubSpot deals when connected. This is why the CRM totals and the deals on the task list can differ. CRM Metrics is the calculation code. Its current source is the RevenueOS sample dataset.

## 1. Dashboard

| Section | Where it comes from | What to explain |
|---|---|---|
| Greeting and date | Saved display name, browser clock and application date | The greeting changes with the viewer’s time of day. |
| Search | Sample tasks from mock-data/tasks.json and loaded Google Calendar meetings | It searches task titles and meetings. Use Tasks to review HubSpot recommendations. |
| Daily Brief · New Qualified Leads | Sample leads.json, processed by CRM Metrics | Counts non-archived leads created in the last 30 days including today. The source list defines qualification. A saved comparison count can override the previous 30 days. |
| Open Sales Pipeline | Sample opportunities.json | The headline adds the value of all currently open deals. The percentage compares the value of deals created in two successive 30-day periods, including deals that have since closed. |
| Deal Win Rate | Same sample opportunities, by won or lost date | Wins divided by wins plus losses over the last 30 days. Open deals are excluded. With no closed deals the rate is undefined. |
| Revenue | Same sample opportunities, by won date | Total value won in the last 30 days compared with the preceding 30. This measures booked deals, not cash received. |
| Quick Access · Today’s Revenue Priorities | HubSpot open deals plus Friday’s playbook, with Gmail, Calendar and Fathom evidence where available | Expand a card to explain the suggested action, evidence and reasoning. Today means closing today. This Week covers today through Sunday. Use All to include overdue and undated deals. Status changes here are local to the interface. |
| Calendar | Google Calendar | Shows the next three dates with meetings from today onward, skipping empty days. Meetings are ordered by time. |
| Industry News & Trends | Tavily searches, AI relevance filtering and stored results | A curated feed of industry and competitor stories from the latest refresh. Open the article for the original reporting. |
| Meeting Summary | Stored Fathom meeting records received by webhook or refresh | Show the recap, recording link when available and action items. An edited action-item deadline is saved in Friday and can affect the next recommendation. |

**Demo tip.** Open a priority, read the evidence, then find the same deal in Tasks. Use the deal name to connect the two screens. The CRM sample list may have different accounts.

## 2. CRM

The CRM tab and Daily Brief use the same calculation service. Its sample inputs are opportunities, events, leads, contacts and organizations under mock-data. The selected period controls closed results. Open pipeline is a current snapshot. The revenue chart has its own time selector.

| Section | How to read it |
|---|---|
| Won Revenue and Deals Won | Sum and count of deals won during the selected period. |
| Open Pipeline | Value of deals still open across stages. |
| Conversion Rate | Deals won divided by all deals won or lost in the selected period. The Dashboard uses a rolling 30 days, so these rates can differ. |
| Activities Due | Unfinished CRM activities overdue or due today, derived from sample events. |
| Revenue Forecast | Compare actual wins with probability-weighted open pipeline over the chart period. |
| Deals by Stage and Sales Pipeline | The first chart counts open deals. The second adds their value by stage. |
| Won vs Lost | Monthly value of deals closed each way in the selected period. |
| Best Owners by Deal Amount | Open pipeline by salesperson. A high ranking indicates a large book of open opportunities. |
| Lost Deal Reasons | Groups losses by recorded reason in the period. |
| Sales Forecast | For open deals expected to close in range, multiply amount by probability and add the results. Use deal probability first, then stage probability. Exclude deals missing both. A £20,000 deal at 60% contributes £12,000. |
| Top Open Deals | Review individual opportunities, owners, amounts, stages and expected close dates. Expand a row for details. |
| Activities | Separates overdue, due today and upcoming work relative to today. |
| Risks / Attention Required | Flags missed close dates, closes within seven days, missing or more than 14-day-old activity, and larger deals without a next activity. These CRM flags are separate from the six recommendation rules. |
| Limitations | Explains gaps such as missing forecast probabilities when the calculation service reports them. |

## 3. Goals

Friday reads the numbered list under “4. Current Goals” in Context/strategy.md. These are management priorities such as client delivery, case studies and reporting. Edit the strategy document to change the list. The screen does not calculate progress from sales activity.

## 4. Company

The six documents in Context supply business background for advisory answers. The Company tab supports editing or uploading replacement content for Company Profile, Products & Services, Strategy and Team. Customers and Metrics are read-only here.

| Document | What it contributes |
|---|---|
| Company Profile | Who the business serves and how it operates |
| Products & Services | Offers, positioning and delivery details |
| Strategy | Priorities and the numbered goals shown on Goals |
| Team | Roles and expertise, including profile details |
| Customers | Documented customer background |
| Metrics | Written business measures and context. The Daily Brief numbers come from the separate CRM calculation service. |

## 5. Tasks

Friday evaluates open HubSpot deals when actions are requested. Each card identifies the account, deal, owner and suggested action. Expand it to read the rationale and any notes. The Dashboard uses the same service. A missing HubSpot connection or fetch failure can leave the list empty, so an empty list alone does not establish that everything is on track.

**The date on screen matters.** Tasks sorts and filters by the HubSpot expected close date. The badges group deals into Overdue, Due today, Due tomorrow, Due this week and Later. Undated deals sort last. Friday calculates a separate action deadline internally. The badge describes the deal close, even when the recommended work is due sooner.

## 6. Settings

- **Profile** uses the company profile and team documents for company and executive details. The editable display name is saved in the browser and personalizes the greeting.
- **Integrations** shows connection status and controls for Gmail, Google Calendar, Microsoft Outlook, HubSpot and Fathom. Gmail supplies email evidence and sending. Google Calendar supplies meetings and scheduling. HubSpot supplies deals. Fathom supplies meeting notes. Outlook is listed as a connection option. The recommendation code checks Gmail for email evidence.

## 7. Proposal Generator · Admin only

1. **Details** collects the client, contact, pasted meeting notes and extra instructions such as agreed pricing.
2. **Sections** uses AI and the proposal knowledge base to suggest content. Review the selection and add custom sections.
3. **Download** produces a Word document and flags items needing input. Review commercial terms before sharing.

## Ask Friday and voice

Use text or speech to ask for priorities, play a brief or request spoken replies. The operational context includes live deal actions, calendar, stored meeting summaries, industry updates, urgent Gmail messages and goals. Advisory answers also use Company documents. The assistant excludes the demo CRM overview. Email sending and scheduling can affect real accounts when connected. For a read-only demo, ask “Which deals need attention today, and what evidence supports each recommendation?”

## Friday’s six recommendation rules

**Separate the input date from the output deadline.** HubSpot supplies an expected close date and next-step text. A matching meeting action can supply a commitment date. Friday uses those facts, plus deal stage, amount and missing fields, to assign a recommended action and deadline. Several rules work even without an input date.

| Rule | Exact trigger | Recommendation | Base priority and deadline |
|---|---|---|---|
| R-001 · Missing next step | Open deal has no next-step text and does not qualify for R-005 | Set a dated next step or reassess whether the deal is active | High · next business day |
| R-002 · Missed close | Open deal’s expected close is strictly before today, even if a next step exists | Requalify today and agree a new dated step if still active | Critical · today |
| R-003 · Agreed date | A matching commitment is dated today or later | Respect the agreed date and check afterwards | Low · first business day after the commitment |
| R-004 · Pending follow-up | A next step exists and either its own deadline has passed or a material event still requires follow-up | Complete the promised step and propose a meeting if needed | High · next business day |
| R-005 · High-value deal without a next step | Stage is exactly Proposal or Decision, amount is at least £10,000 and next-step text is absent | Review the deal strategy with the owner and agree a decision path | High · next business day |
| R-006 · Incomplete deal data | Stage, owner or value is missing. Zero value also counts as missing | Correct the CRM record internally | Medium · second business day from today |

### How the rules work together

- Business days skip Saturday and Sunday. The calculation has no holiday calendar. An action due tomorrow, today or earlier rises to at least High. Critical stays Critical.
- R-001 through R-005 produce at most one combined recommendation per deal. Friday uses the highest base priority and earliest deadline. R-005 replaces R-001 for qualifying deals. R-006 can add a separate cleanup task.
- AI can explain the evidence or combine matching rules. When no rule among R-001 through R-005 matches, AI can suggest an action or leave the deal alone. This is separate from the six fixed rules.
- **R-003 caveat** · The live implementation treats a dated action item from a matching Fathom summary as a commitment. A calendar booking alone does not trigger it. Verify that the item really represents a buyer decision before describing it that way.
- **R-004 caveat** · The current HubSpot mapping supplies next-step text but leaves its due date empty. The live action service supplies no pending seller events, and imported meeting deadlines are marked as commitments only. R-004 is defined but has no triggering input in this live path.

### Three examples for the call

1. A deal closes today and has no next step. The badge says Due today. R-002 waits until the close date has passed. R-001 can already ask the owner for a next step by the next business day.
2. A £15,000 Proposal has no next step and was due to close yesterday. R-005 and R-002 combine into one Critical recommendation due today. A missing owner would also create R-006.
3. A buyer decision is recorded for Friday. R-003 schedules the check for Monday. If an independent rule also matches, the combined deadline can be earlier.

## Verification notes for the presenter

Reviewed the workspace implementation on 29 December 2026. Actual account connections, deployed version and record freshness were not verified. Key references are frontend/components/CeoDashboard.tsx, UrgentEmails.tsx, CrmDashboard.tsx, frontend/app/tasks/page.tsx, frontend/lib/data.ts and backend/app/{crm_metrics,mock_crm_client,actions_mapper,playbook,context_loader}.py.
