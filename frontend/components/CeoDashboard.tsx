"use client";

import React, { useEffect, useMemo, useState } from "react";
import type { DashboardData } from "@/lib/data";
import type { CrmOverview } from "@/lib/crmTypes";
import { classifyMeeting } from "@/lib/timeline";
import { useHighlight } from "@/lib/highlight-context";
import { useFounderName } from "@/lib/founderName";
import { C, PAGE_BG, CARD_BG, priorityOf } from "@/lib/dashboardTokens";
import UrgentEmails from "./UrgentEmails";
import IndustryUpdates from "./IndustryUpdates";

// ---------------------------------------------------------------------------
// TOKENS — shared light palette from lib/dashboardTokens for page/card
// background and body text. ACCENT_* stay local to this file (not written
// into dashboardTokens.ts) since this blue-header color format is specific
// to the Dashboard page only — CRM/Goals/Company/Tasks/Profile keep their
// existing look.
// ---------------------------------------------------------------------------

const ACCENT_BLUE = "#2563EB";
const ACCENT_UP = "#2BAF6A";
const ACCENT_DOWN = "#EF6B6B";

// Soft, low-opacity but two-layered shadow — reads as real depth rather than
// a flat/AI-generated look, without being heavy.
const CARD_SHADOW = "0 1px 3px rgba(16,24,40,0.08), 0 1px 2px rgba(16,24,40,0.04)";

// Daily Brief card accents (label + single border) — the same hues the CRM
// page's charts use (see CrmDashboard.tsx's STAGE_COLORS) — the only accent
// colors used anywhere on the site.
const BRIEF_ACCENT = {
  blue: "#3B82F6",
  amber: "#F59E0B",
  green: "#2BAF6A",
  red: "#EF6B6B",
} as const;

const TYPE_LABEL: Record<string, string> = {
  approval_needed: "Approval needed",
  escalation: "Escalation",
  decision_needed: "Decision needed",
  personal_commitment: "Personal commitment",
};

// ---------------------------------------------------------------------------
// CHAT-DRIVEN HIGHLIGHT — a question in Ask Friday ("what meetings do I have
// today?") expands the matching card and flashes it with a golden glow for
// ~2.5s, which then fades away on its own (see .glow-flash below).
// ---------------------------------------------------------------------------

interface Glow {
  section: string;
  itemIds?: string[]; // specific entities the answer named or matched a filter for
  ts: number;
}

const GLOW_GOLD = "#EAB308";

/** Glow className + CSS-var color for one element. Callers also key the element
 * by the glow's `ts` so the flash restarts even when the same card is
 * highlighted twice in a row. The animation only paints box-shadow, so the
 * element keeps its own border, radius and shadow before and after it. */
function glowProps(active: boolean): { className: string; style: React.CSSProperties } {
  if (!active) return { className: "", style: {} };
  return {
    className: " glow-flash",
    style: { ["--glow" as unknown as string]: GLOW_GOLD } as React.CSSProperties,
  };
}

// ---------------------------------------------------------------------------
// HELPERS
// ---------------------------------------------------------------------------

const fmtGbp = (n: number) => `£${n.toLocaleString("en-GB")}`;
const fmtDay = (iso: string) =>
  new Date(iso + "T00:00:00").toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
const fmtFullDay = (iso: string) =>
  new Date(iso + "T00:00:00").toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
    year: "numeric",
  });
const to12h = (t: string) => {
  const [h, m] = t.split(":").map(Number);
  const period = h >= 12 ? "PM" : "AM";
  const hr = h % 12 === 0 ? 12 : h % 12;
  return `${hr}:${m.toString().padStart(2, "0")} ${period}`;
};

// Time-of-day greeting, deliberately computed from the BROWSER's own clock
// (not data.now / FRIDAY_TZ) so each viewer gets "morning/afternoon/evening"
// correct for wherever they actually are — the CEO in the UK and the team
// in India should each see a greeting that matches their own local time,
// not one shared server timezone. Matches AskFriday.tsx's timeGreeting(),
// which already worked this way. This is purely cosmetic (just which words
// show), unlike due-date/overdue logic elsewhere, which stays on the single
// shared FRIDAY_TZ so the underlying data never disagrees with itself
// depending on who's looking. founderName comes from useFounderName() (see
// lib/founderName.ts) — the name someone set on the Profile page, falling
// back to Context/team.md's CEO name.
function greetingFor(founderName: string): string {
  // Guest login (see app/login/page.tsx's "Continue as Guest") sets this
  // exact name via setFounderName("Guest") — a fixed welcome instead of the
  // time-of-day greeting, since "Good morning, Guest" reads oddly for a
  // one-off visitor rather than the actual founder/team.
  if (founderName === "Guest") return "Welcome Guest";
  const hour = new Date().getHours();
  if (hour < 12) return `Good morning, ${founderName}`;
  if (hour < 17) return `Good afternoon, ${founderName}`;
  return `Good evening, ${founderName}`;
}

// The 2x2 grid below "Daily Brief". Financial Performance / Sales & Guarantee
// Pipeline / Spend & Notifications live on their own /crm page (see
// CrmDashboard.tsx) instead of a collapsible accordion here.
const GRID_CARDS = [
  { key: "tasks", title: "Today's Revenue Priorities", subtitle: null },
  { key: "calendar", title: "Calendar", subtitle: null },
  { key: "industry", title: "Industry News & Trends", subtitle: null },
  { key: "meetings", title: "Meeting Summary", subtitle: null },
] as const;

// ---------------------------------------------------------------------------
// COMPONENT
// ---------------------------------------------------------------------------

export default function CeoDashboard({ data }: { data: DashboardData }) {
  const { tasks, calendar, meetingSummaries } = data;
  const founderName = useFounderName();

  // Daily Brief's revenue/pipeline/conversion tiles are real CRM data
  // (see backend/app/crm_metrics.py via GET /api/crm), fetched client-side —
  // same self-contained-widget pattern as IndustryUpdates/UrgentEmails —
  // rather than the mock revenue.json/pipeline.json this used to read.
  const [crm, setCrm] = useState<CrmOverview | null>(null);
  const [crmLoading, setCrmLoading] = useState(true);

  useEffect(() => {
    fetch("/api/crm?range=month", { cache: "no-store" })
      .then((res) => res.json())
      .then(setCrm)
      .catch(() => setCrm({ configured: false, message: "Could not reach the Friday backend." }))
      .finally(() => setCrmLoading(false));
  }, []);

  // Open by default — Quick Access stays expanded; clicking a card's header
  // still toggles it closed if the user wants to collapse it.
  const [gridOpen, setGridOpen] = useState<Record<string, boolean>>({
    tasks: true,
    team: true,
    calendar: true,
    industry: true,
    meetings: true,
  });
  const toggleGridCard = (key: string) => setGridOpen((prev) => ({ ...prev, [key]: !prev[key] }));

  // --- Chat-driven highlight (see lib/highlight-context.tsx) --------------
  const { target } = useHighlight();
  const [glow, setGlow] = useState<Glow | null>(null);

  useEffect(() => {
    if (!target) return;
    setGridOpen((prev) => ({ ...prev, [target.section]: true }));

    const scrollTimer = setTimeout(() => {
      document.getElementById(`section-${target.section}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 80);

    // The flash fades out by itself (CSS animation, ~2.6s); a new question
    // replaces `glow` with a new ts, which restarts it.
    setGlow({ section: target.section, itemIds: target.itemIds, ts: target.ts });

    return () => clearTimeout(scrollTimer);
  }, [target]);

  // --- Search (clients, tasks, meetings) -----------------------------------
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();

  const searchResults = useMemo(() => {
    if (!q) return [];
    const out: { section: string; label: string; sub: string }[] = [];
    tasks.forEach((t) => {
      if (
        t.title.toLowerCase().includes(q) ||
        (t.by ?? "").toLowerCase().includes(q) ||
        t.desc.toLowerCase().includes(q)
      )
        out.push({ section: "tasks", label: t.title, sub: TYPE_LABEL[t.type] ?? t.type });
    });
    calendar.forEach((m) => {
      if (m.name.toLowerCase().includes(q))
        out.push({ section: "calendar", label: m.name, sub: fmtDay(m.date) });
    });
    return out.slice(0, 8);
  }, [q, tasks, calendar]);

  const jumpToSection = (key: string) => {
    setGridOpen((prev) => ({ ...prev, [key]: true }));
    setQuery("");
    setTimeout(() => {
      document
        .getElementById(`section-${key}`)
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 50);
  };

  // The next 3 days that actually HAVE a meeting, for the Calendar grid card
  // — an empty day (no meetings) is skipped entirely rather than shown as
  // "No meetings", so the card always surfaces 3 real days to look at
  // instead of padding with blanks. Searches up to 30 days ahead; if fewer
  // than 3 such days exist in that window, shows however many were found.
  // Built via Date.UTC rather than `new Date(iso + "T00:00:00")` — the
  // latter parses as LOCAL midnight, and a later .toISOString() then
  // converts back to UTC, silently shifting the date back a day whenever
  // the server's local timezone is ahead of UTC (e.g. IST) — this exact bug
  // was observed directly when building this feature.
  const SEARCH_WINDOW_DAYS = 30;
  const daysNext3 = useMemo(() => {
    const [y, m, d] = data.today.split("-").map(Number);
    const start = new Date(Date.UTC(y, m - 1, d));
    const found: { iso: string; meetings: typeof calendar }[] = [];
    for (let i = 0; i < SEARCH_WINDOW_DAYS && found.length < 3; i++) {
      const dt = new Date(start);
      dt.setUTCDate(start.getUTCDate() + i);
      const iso = dt.toISOString().slice(0, 10);
      const meetings = calendar
        .filter((mt) => mt.date === iso)
        .sort((a, b) => a.time.localeCompare(b.time));
      if (meetings.length > 0) found.push({ iso, meetings });
    }
    return found;
  }, [data.today, calendar]);

  return (
    <div
      style={{
        minHeight: "100%",
        fontFamily: "'Inter', system-ui, sans-serif",
        color: C.ink,
        background: PAGE_BG,
      }}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
        .expand-panel { animation: expandIn 0.25s ease-out; overflow: hidden; }
        @keyframes expandIn { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: translateY(0); } }
        .glow-flash { animation: glowFlash 2.6s ease-in-out; }
        @keyframes glowFlash {
          0% { box-shadow: 0 0 0 0 transparent; }
          12%, 70% { box-shadow: 0 0 0 2px var(--glow), 0 0 18px 3px color-mix(in srgb, var(--glow) 45%, transparent); }
          100% { box-shadow: 0 0 0 0 transparent; }
        }
      `}</style>

      <div className="max-w-6xl mx-auto px-6 py-6">
        {/* ---------------- HEADER ---------------- */}
        <div className="flex flex-wrap items-center justify-between gap-4 mb-5">
          <div>
            <h1 className="text-[25px] font-bold tracking-tight">{greetingFor(founderName)}</h1>
            <p className="text-sm mt-0.5" style={{ color: C.muted }}>
              CEO Dashboard · Strategic overview for BookMySales · {fmtFullDay(data.today)}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <div className="relative">
              <div
                className="flex items-center gap-2 px-3.5 py-2 rounded-lg text-sm"
                style={{ background: CARD_BG, border: `1px solid ${C.border}`, boxShadow: CARD_SHADOW }}
              >
                <input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search clients, tasks…"
                  className="bg-transparent outline-none w-44"
                  style={{ color: C.ink }}
                />
                {query && (
                  <button
                    onClick={() => setQuery("")}
                    aria-label="Clear search"
                    className="shrink-0 text-base leading-none"
                    style={{ color: C.faint }}
                  >
                    ×
                  </button>
                )}
              </div>

              {q && (
                <div
                  className="absolute right-0 mt-2 w-80 rounded-lg z-20 overflow-hidden"
                  style={{
                    background: CARD_BG,
                    border: `1px solid ${C.border}`,
                    boxShadow: "0 12px 32px -12px rgba(0,0,0,0.5)",
                  }}
                >
                  {searchResults.length === 0 ? (
                    <div className="px-4 py-3 text-xs" style={{ color: C.faint }}>
                      No matches for &ldquo;{query}&rdquo;.
                    </div>
                  ) : (
                    searchResults.map((r, i) => (
                      <button
                        key={i}
                        onClick={() => jumpToSection(r.section)}
                        className="w-full text-left px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-gray-50"
                        style={{
                          borderBottom:
                            i < searchResults.length - 1 ? `1px solid ${C.border}` : "none",
                        }}
                      >
                        <span className="min-w-0">
                          <span className="block text-[13px] font-medium truncate" style={{ color: C.ink }}>
                            {r.label}
                          </span>
                          <span className="block text-[11px]" style={{ color: C.faint }}>
                            {r.sub}
                          </span>
                        </span>
                        <span className="text-[11px] shrink-0" style={{ color: C.teal }}>
                          {GRID_CARDS.find((c) => c.key === r.section)?.title ?? r.section}
                        </span>
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* ---------------- DAILY BRIEF ---------------- */}
        <div
          className="rounded-2xl p-5 mb-4"
          style={{ background: CARD_BG, border: `0.5px solid ${ACCENT_BLUE}`, boxShadow: CARD_SHADOW }}
        >
          <h2 className="text-[19px] font-bold tracking-tight mb-4">Daily Brief</h2>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Card 1: New Qualified Leads — real data from CRM Contacts
              (see crm_metrics.build_qualified_leads / mock_crm_client.get_leads),
              not the Deals pipeline. Absolute change (current - previous, both
              from the live 30-day windows the backend already computes) is the
              primary comparison, with %-change shown smaller/secondary next to
              it — a raw count swing like 8->19 reads as a distorted "+137.5%"
              if percentage is the headline, so the count itself leads here. */}
          <BriefTile
            label="New Qualified Leads"
            accent={BRIEF_ACCENT.blue}
            value={
              crmLoading
                ? "—"
                : !crm?.configured || crm.qualified_leads?.count_last_30_days == null
                ? "N/A"
                : String(crm.qualified_leads.count_last_30_days)
            }
            customComparison={
              crm?.configured &&
              crm.qualified_leads?.count_last_30_days != null &&
              crm.qualified_leads?.count_previous_30_days != null ? (
                (() => {
                  const current = crm.qualified_leads!.count_last_30_days!;
                  const previous = crm.qualified_leads!.count_previous_30_days!;
                  const absChange = current - previous;
                  if (absChange === 0) {
                    return (
                      <p className="inline-flex items-center justify-center gap-1 text-[15px] font-semibold mt-1.5" style={{ color: C.muted }}>
                        <span aria-hidden className="leading-none">→</span>
                        0%
                      </p>
                    );
                  }
                  const positive = absChange > 0;
                  return (
                    <p className="inline-flex items-center justify-center gap-1 mt-1.5">
                      <span
                        className="text-[15px] font-semibold"
                        style={{ color: positive ? ACCENT_UP : ACCENT_DOWN }}
                      >
                        {positive ? "↑" : "↓"} {Math.abs(absChange)} lead{Math.abs(absChange) === 1 ? "" : "s"}
                      </span>
                    </p>
                  );
                })()
              ) : undefined
            }
            subtext={
              crm?.configured
                ? [
                    <span key="vs" className="text-[10px]" style={{ color: C.faint }}>
                      vs previous {crm.qualified_leads?.window_days ?? 30} days
                    </span>,
                  ]
                : [crm?.message ?? "CRM not connected"]
            }
          />

          {/* Card 2: Open Sales Pipeline — real CRM data. Comparison is the
              absolute $ change (same display pattern as New Qualified Leads):
              value of ALL deals (any status — "opened" means "created", not
              "still open today") grouped by their own start date (add_time),
              trailing 30 days vs. the 30 days before that (see
              crm_metrics.build_pipeline_rolling) — not the same as the
              point-in-time total_open_value shown as the big number, which
              only counts deals that are open right now. */}
          <BriefTile
            label="Open Sales Pipeline"
            accent={BRIEF_ACCENT.amber}
            value={crmLoading ? "—" : crm?.configured ? fmtGbp(crm.kpis!.open_pipeline_value) : "N/A"}
            customComparison={
              crm?.configured &&
              crm.pipeline_rolling?.value_last_30_days != null &&
              crm.pipeline_rolling?.value_previous_30_days != null ? (
                (() => {
                  const current = crm.pipeline_rolling!.value_last_30_days!;
                  const previous = crm.pipeline_rolling!.value_previous_30_days!;
                  const absChange = current - previous;
                  if (absChange === 0) {
                    return (
                      <p className="inline-flex items-center justify-center gap-1 text-[15px] font-semibold mt-1.5" style={{ color: C.muted }}>
                        <span aria-hidden className="leading-none">→</span>
                        0%
                      </p>
                    );
                  }
                  const positive = absChange > 0;
                  return (
                    <p className="inline-flex items-center justify-center gap-1 mt-1.5">
                      <span
                        className="text-[15px] font-semibold"
                        style={{ color: positive ? ACCENT_UP : ACCENT_DOWN }}
                      >
                        {positive ? "↑" : "↓"} {fmtGbp(Math.abs(absChange))}
                      </span>
                    </p>
                  );
                })()
              ) : undefined
            }
            subtext={
              crm?.configured
                ? [
                    <span key="vs" className="text-[10px]" style={{ color: C.faint }}>
                      vs previous {crm.pipeline_rolling?.window_days ?? 30} days
                    </span>,
                  ]
                : [crm?.message ?? "CRM not connected"]
            }
          />

          {/* Card 3: Deal Win Rate — real CRM data, trailing window (see
              WIN_RATE_WINDOW_DAYS), compared against the equal-length window
              immediately before it. */}
          <BriefTile
            key={glow?.section === "pipeline" ? `winrate-${glow.ts}` : "winrate"}
            label="Deal Win Rate"
            accent={BRIEF_ACCENT.blue}
            value={
              crmLoading
                ? "—"
                : !crm?.configured
                ? "N/A"
                : crm.win_rate?.rate_pct == null
                ? "N/A"
                : `${crm.win_rate.rate_pct}%`
            }
            badge={
              crm?.configured && crm.win_rate?.pct_change_vs_previous_period != null
                ? {
                    text: `${crm.win_rate.pct_change_vs_previous_period}%`,
                    positive:
                      crm.win_rate.pct_change_vs_previous_period === 0
                        ? "neutral"
                        : crm.win_rate.pct_change_vs_previous_period > 0,
                  }
                : undefined
            }
            subtext={
              crm?.configured
                ? [
                    crm.win_rate ? (
                      <span key="vs" className="text-[10px]" style={{ color: C.faint }}>
                        vs previous {crm.win_rate.window_days} days
                      </span>
                    ) : (
                      "no win-rate data available"
                    ),
                  ].filter(Boolean)
                : [crm?.message ?? "CRM not connected"]
            }
            glow={glow?.section === "pipeline"}
          />

          {/* Card 4: Revenue Achieved — real CRM data + configurable monthly
              window (see crm_metrics.REVENUE_WINDOW_DAYS), same rolling-window
              pattern as the other three Daily Brief cards — value is won
              revenue over the trailing window, badge is %-change vs the
              equal-length window before it. */}
          <BriefTile
            key={glow?.section === "financial" ? `revenue-${glow.ts}` : "revenue"}
            label="Revenue"
            accent={BRIEF_ACCENT.amber}
            value={crmLoading ? "—" : crm?.configured ? fmtGbp(crm.revenue_rolling?.won_revenue ?? 0) : "N/A"}
            badge={
              crm?.configured && crm.revenue_rolling?.pct_change_vs_previous_period != null
                ? {
                    text: `${crm.revenue_rolling.pct_change_vs_previous_period}%`,
                    positive:
                      crm.revenue_rolling.pct_change_vs_previous_period === 0
                        ? "neutral"
                        : crm.revenue_rolling.pct_change_vs_previous_period > 0,
                  }
                : undefined
            }
            subtext={
              crm?.configured
                ? [
                    <span key="vs" className="text-[10px]" style={{ color: C.faint }}>
                      vs previous {crm.revenue_rolling?.window_days ?? 30} days
                    </span>,
                  ]
                : [crm?.message ?? "CRM not connected"]
            }
            glow={glow?.section === "financial"}
          />
        </div>
        </div>

        {/* ---------------- QUICK ACCESS: Actions | Calendar / Industry Updates | Meeting Summary ---------------- */}
        <div
          className="rounded-2xl p-5 mb-4"
          style={{ background: CARD_BG, border: `0.5px solid ${ACCENT_BLUE}`, boxShadow: CARD_SHADOW }}
        >
          <div className="pb-4 mb-4 border-b" style={{ borderColor: C.border }}>
            <h2 className="text-[19px] font-bold tracking-tight">Quick Access</h2>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {GRID_CARDS.map((c) => (
              <div
                key={glow?.section === c.key ? `${c.key}-${glow.ts}` : c.key}
                id={`section-${c.key}`}
                className={`rounded-xl overflow-hidden scroll-mt-6${glowProps(glow?.section === c.key).className}`}
                style={{
                  background: CARD_BG,
                  border: `1px solid ${C.border}`,
                  boxShadow: CARD_SHADOW,
                  ...glowProps(glow?.section === c.key).style,
                }}
              >
              <button
                onClick={() => toggleGridCard(c.key)}
                className="w-full flex items-center justify-between px-5 py-3.5"
                style={{ background: ACCENT_BLUE }}
              >
                <div className="flex flex-col items-start">
                  <span className="text-[13.5px] font-semibold tracking-tight text-white">{c.title}</span>
                  {c.subtitle && (
                    <span className="text-[11px] text-white/75">{c.subtitle}</span>
                  )}
                </div>
                <span
                  aria-hidden
                  className="text-white text-xs leading-none"
                  style={{
                    display: "inline-block",
                    transform: gridOpen[c.key] ? "rotate(180deg)" : "rotate(0deg)",
                    transition: "transform 0.2s ease",
                  }}
                >
                  ▾
                </span>
              </button>
              {gridOpen[c.key] && (
                <div
                  className="expand-panel px-5 pb-5 pt-1 overflow-y-auto overflow-x-hidden"
                  style={{ borderTop: `1px solid ${C.border}`, maxHeight: 420 }}
                >
                  {c.key === "tasks" && <UrgentEmails />}
                  {c.key === "calendar" && (
                    <Calendar3DayContent daysNext3={daysNext3} today={data.today} now={data.now} glow={glow} />
                  )}
                  {c.key === "industry" && <IndustryUpdates />}
                  {c.key === "meetings" && <MeetingSummariesContent summaries={meetingSummaries} />}
                </div>
              )}
            </div>
          ))}
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// BRIEF TILE — the 4 Daily Brief cards (New Qualified Leads, Open Sales
// Pipeline, Deal Win Rate, Revenue Achieved This Month). Centered: colored
// label, big metric, optional %-change badge (green/red + arrow), optional
// progress bar (Revenue card only), and muted subtext. Single 1px border in
// the card's accent color.
// ---------------------------------------------------------------------------

function BriefTile({
  label,
  accent,
  value,
  badge,
  customComparison,
  progressLabel,
  progressPct,
  subtext,
  glow,
}: {
  label: string;
  accent: string;
  value: string;
  badge?: { text: string; positive: boolean | "neutral" };
  customComparison?: React.ReactNode;
  progressLabel?: string;
  progressPct?: number;
  subtext: React.ReactNode[];
  glow?: boolean;
}) {
  const g = glowProps(!!glow);
  return (
    <div
      className={`relative rounded-xl px-5 py-6 text-center flex flex-col items-center${g.className}`}
      style={{ background: CARD_BG, border: `1.5px solid ${accent}`, ...g.style }}
    >
      <p className="text-xs font-bold uppercase tracking-wide mb-2" style={{ color: accent }}>{label}</p>

      <p className="text-[31px] font-extrabold leading-tight tracking-tight" style={{ color: C.ink }}>{value}</p>

      {badge && (
        <p
          className="inline-flex items-center justify-center gap-1 text-[15px] font-semibold mt-1.5"
          style={{ color: badge.positive === "neutral" ? C.muted : badge.positive ? ACCENT_UP : ACCENT_DOWN }}
        >
          <span aria-hidden className="leading-none">
            {badge.positive === "neutral" ? "→" : badge.positive ? "↑" : "↓"}
          </span>
          {badge.text}
        </p>
      )}

      {customComparison}

      {progressLabel && (
        <p className="text-xs mt-2" style={{ color: C.muted }}>{progressLabel}</p>
      )}
      {progressPct !== undefined && (
        <div className="w-full h-1.5 rounded-full mt-2 mb-1 overflow-hidden" style={{ background: "#E5E7EB" }}>
          <div
            className="h-full rounded-full"
            style={{ width: `${Math.max(0, Math.min(100, progressPct))}%`, background: ACCENT_UP }}
          />
        </div>
      )}

      <div className="mt-2 flex flex-col gap-0.5 max-w-[240px]">
        {subtext.map((line, i) => (
          <p key={i} className="text-xs leading-snug" style={{ color: C.muted }}>{line}</p>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// SECTION CONTENTS
// ---------------------------------------------------------------------------

function Calendar3DayContent({
  daysNext3,
  today,
  now,
  glow,
}: {
  daysNext3: {
    iso: string;
    meetings: { time: string; durationMin: number; name: string; priority: string }[];
  }[];
  today: string;
  now: string; // "HH:MM" real current time
  glow: Glow | null;
}) {
  // Rebuild the real "now" instant from the server-computed date + time so the
  // client classifies meetings against the same clock the rest of the app uses.
  const nowDate = new Date(`${today}T${now}:00`);

  // Only "today" gets the special "Today" label — every other day in the
  // window (including tomorrow) just shows its actual weekday + date.
  const dayLabel = (iso: string): { top: string; bottom: string } => {
    const datePart = fmtDay(iso).split(", ")[1]; // e.g. "Sep 18"
    if (iso === today) return { top: "Today", bottom: datePart };
    return { top: fmtDay(iso).split(",")[0], bottom: datePart };
  };

  if (daysNext3.length === 0) {
    return (
      <div className="text-xs pt-2" style={{ color: C.faint }}>
        No meetings scheduled in the next 30 days.
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3 pt-2 max-h-56 overflow-y-auto overflow-x-hidden -mr-2.5 pr-2.5">
      {daysNext3.map((day) => {
        const isToday = day.iso === today;
        const statuses = day.meetings.map(
          (m) => classifyMeeting(day.iso, m.time, m.durationMin, nowDate).status
        );
        // The first still-upcoming meeting today is the "next" one.
        const nextIdx = isToday ? statuses.indexOf("upcoming") : -1;
        return (
          <div key={day.iso}>
            <div className="flex items-baseline gap-1.5 mb-1.5">
              <span className="text-xs font-semibold" style={{ color: isToday ? ACCENT_BLUE : C.ink }}>
                {dayLabel(day.iso).top}
              </span>
              <span className="text-[11px]" style={{ color: C.faint }}>{dayLabel(day.iso).bottom}</span>
            </div>
            {day.meetings.length === 0 ? (
              <div className="text-xs pb-1" style={{ color: C.faint }}>No meetings</div>
            ) : (
              <div className="flex flex-col">
                {day.meetings.map((m, i) => {
                  const pStyle = priorityOf(m.priority);
                  const status = day.iso < today ? "done" : statuses[i];
                  const done = status === "done";
                  const live = status === "in_progress";
                  const isNext = i === nextIdx;
                  const meetingId = `${day.iso}|${m.time}|${m.name}`;
                  const isGlow = glow?.section === "calendar" && !!glow.itemIds?.includes(meetingId);
                  const g = glowProps(isGlow);
                  return (
                    <div
                      key={isGlow ? `${i}-${glow?.ts}` : i}
                      className={`py-2 row-separator${isGlow ? " rounded-md px-2 -mx-2" : ""}${g.className}`}
                      style={{ opacity: done ? 0.55 : 1, ...g.style }}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: pStyle.color }} />
                          <span
                            className="text-[13px] font-medium truncate"
                            style={{ color: m.priority === "critical" ? C.down : C.ink }}
                          >
                            {m.name}
                          </span>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className="text-xs" style={{ color: C.faint }}>{to12h(m.time)}</span>
                          {live && (
                            <span
                              className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full"
                              style={{ background: "#FEE2E2", color: C.down }}
                            >
                              now
                            </span>
                          )}
                          {isNext && !live && (
                            <span
                              className="text-[10px] font-semibold px-1.5 py-0.5 rounded-full"
                              style={{ background: "rgba(37,99,235,0.1)", color: ACCENT_BLUE }}
                            >
                              next
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// MEETING SUMMARIES (Fathom)
// ---------------------------------------------------------------------------

// First bullet point in a Fathom markdown summary, stripped of markdown link/
// bold syntax — used as the 1-line "key takeaway" (the "## Key Takeaways"
// section's first bullet is reliably the first bullet in the whole document).
// Fathom's own bullet text often already starts with its own "Goal:"/
// "Objective:" label (e.g. "- **Goal:** Use AI to..."); that leading label is
// stripped here so the card's own "Goal:" heading isn't duplicated
// ("Goal: Goal: Use AI to...").
const LEADING_LABEL_RE = /^(goal|objective|takeaway|summary)\s*:\s*/i;

function extractFirstBullet(markdown: string | null): string | null {
  if (!markdown) return null;
  for (const line of markdown.split("\n")) {
    const m = line.match(/^\s*[-*]\s+(.+)$/);
    if (m) {
      return m[1]
        .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
        .replace(/\*\*([^*]+)\*\*/g, "$1")
        .replace(LEADING_LABEL_RE, "")
        .trim();
    }
  }
  return null;
}

function MeetingSummariesContent({ summaries }: { summaries: DashboardData["meetingSummaries"] }) {
  // Optimistic local overlay for due dates set via the PATCH below, keyed by
  // "recordingId:index" — avoids re-fetching all meeting summaries just to
  // reflect one saved date.
  const [dueDateOverrides, setDueDateOverrides] = useState<Record<string, string | null>>({});

  if (summaries.length === 0) {
    return (
      <p className="text-xs leading-relaxed" style={{ color: C.faint }}>
        No meeting summaries yet. These appear automatically once Fathom finishes processing a recorded meeting.
      </p>
    );
  }

  return (
    <div className="flex flex-col max-h-56 overflow-y-auto overflow-x-hidden -mr-2.5 pr-2.5">
      {summaries.map((m) => {
        const takeaway = extractFirstBullet(m.summary_markdown);
        const action = m.action_items[0] ?? null;
        const overrideKey = `${m.recording_id}:0`;
        const dueDate = overrideKey in dueDateOverrides ? dueDateOverrides[overrideKey] : action?.due_date ?? null;
        return (
          <div
            key={m.recording_id}
            className="py-2.5 row-separator"
          >
            <div className="flex items-start justify-between gap-2">
              <p className="text-[13px] font-medium leading-snug text-slate-900 truncate">{m.title}</p>
              <span className="text-xs shrink-0" style={{ color: C.faint }}>
                {m.started_at ? fmtDay(m.started_at.slice(0, 10)) : fmtDay(m.received_at.slice(0, 10))}
              </span>
            </div>
            {takeaway && (
              <p className="text-xs mt-1.5 leading-snug" style={{ color: C.muted }}>
                <span className="font-medium" style={{ color: C.ink }}>Goal:</span> {takeaway}
              </p>
            )}
            {action && (
              <div className="text-xs mt-1 leading-snug" style={{ color: C.muted }}>
                <p>
                  <span className="font-medium" style={{ color: C.ink }}>Action:</span> {action.text}
                </p>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1">
                  {action.owner && (
                    <span style={{ color: C.faint }}>{action.owner}</span>
                  )}
                  <ActionItemDueDate
                    recordingId={m.recording_id}
                    index={0}
                    dueDate={dueDate}
                    onSaved={(next) => setDueDateOverrides((prev) => ({ ...prev, [overrideKey]: next }))}
                  />
                </div>
              </div>
            )}
            {m.meeting_url && (
              <a
                href={m.meeting_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-xs mt-2 font-medium"
                style={{ color: ACCENT_BLUE }}
              >
                Meeting notes
              </a>
            )}
          </div>
        );
      })}
    </div>
  );
}

// Fathom never provides a due date for an action item (its schema has no
// such field) — this is the CEO's own manual tracking, saved via
// PATCH /api/meeting-summaries/{id}/action-items/{index}. Real, editable
// data the CEO enters, never a value invented from Fathom's own content.
function ActionItemDueDate({
  recordingId,
  index,
  dueDate,
  onSaved,
}: {
  recordingId: string;
  index: number;
  dueDate: string | null;
  onSaved: (dueDate: string | null) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [draft, setDraft] = useState(dueDate ?? "");

  async function save(value: string | null) {
    setSaving(true);
    try {
      const res = await fetch(`/api/meeting-summaries/${recordingId}/action-items/${index}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ due_date: value }),
      });
      if (res.ok) {
        onSaved(value);
        setEditing(false);
      }
    } finally {
      setSaving(false);
    }
  }

  if (editing) {
    return (
      <span className="inline-flex items-center gap-1">
        <input
          type="date"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          className="text-[11px] rounded border px-1 py-0.5"
          style={{ borderColor: C.border, color: C.ink, background: CARD_BG, colorScheme: "light" }}
          disabled={saving}
          autoFocus
        />
        <button
          onClick={() => save(draft || null)}
          disabled={saving || !draft}
          className="text-[11px] font-medium disabled:opacity-40"
          style={{ color: ACCENT_BLUE }}
        >
          Save
        </button>
        <button onClick={() => setEditing(false)} disabled={saving} className="text-[11px]" style={{ color: C.faint }}>
          Cancel
        </button>
      </span>
    );
  }

  if (dueDate) {
    return (
      <button
        onClick={() => {
          setDraft(dueDate);
          setEditing(true);
        }}
        className="hover:underline"
        style={{ color: C.faint }}
      >
        Due {fmtDay(dueDate)}
      </button>
    );
  }

  // No due date set and it wasn't mentioned/entered — show nothing rather
  // than an "Add due date" prompt every action item would otherwise carry.
  return null;
}

