"use client";

import { useEffect, useMemo, useState } from "react";
import { CheckSquare } from "lucide-react";
import DealEmailSignal from "@/components/DealEmailSignal";

// tasks.json is deliberately not shown here — "Today's Priorities" replaces
// the old task list entirely rather than merging it in; this page now shows
// only actions.json.
interface Action {
  actionId: string;
  priority: string; // kept on the data model, not displayed here anymore — see closeDateTag
  action: string;
  owner: string;
  due: string;
  status: string;
  opportunityId: string;
  deal: string;
  account: string;
  value: number;
  expectedClose: string | null;
  whyNow: string;
  source: string;
  rule: string;
  timeHorizon: string;
  userDecision: string;
  notes: string;
}

// Same scheme as UrgentEmails.tsx's closeDateTag — driven by the CRM's own
// expected close date, not the old Critical/High/Low priority tier, so this
// page and Today's Revenue Priorities agree on what "urgent" means instead
// of showing two different classification systems for the same deals.
function closeDateTag(expectedClose: string | null): { label: string; className: string; rank: number } | null {
  if (!expectedClose) return null;
  const today = new Date();
  const todayStr = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  const date = new Date(expectedClose + "T00:00:00");
  const base = new Date(todayStr + "T00:00:00");
  const days = Math.round((date.getTime() - base.getTime()) / 86400000);
  if (Number.isNaN(days)) return null;
  if (days < 0) return { label: "Overdue", className: "bg-red-200 text-red-800", rank: 0 };
  if (days === 0) return { label: "Due today", className: "bg-red-100 text-red-700", rank: 1 };
  if (days === 1) return { label: "Due tomorrow", className: "bg-amber-100 text-amber-700", rank: 2 };
  // "This week" means the current Mon-Sun calendar week, not just "within 7
  // rolling days" — a date 5 days out can still be NEXT week if today is
  // already Thursday or later, so this is bounded by the real end-of-week
  // (the upcoming Sunday), not a fixed day count.
  const daysUntilEndOfWeek = (7 - base.getDay()) % 7;
  if (days <= daysUntilEndOfWeek) return { label: "Due this week", className: "bg-amber-100 text-amber-700", rank: 3 };
  return { label: "Later", className: "bg-gray-100 text-slate-600", rank: 4 };
}

const UNRANKED = 5;

const CLOSE_FILTERS = ["all", "Overdue", "Due today", "Due tomorrow", "Due this week"] as const;
type CloseFilter = (typeof CLOSE_FILTERS)[number];

function FilterPill({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={`text-xs font-medium px-3 py-1.5 rounded-full capitalize transition-colors ${
        active
          ? "bg-sky-50 text-sky-700"
          : "bg-white text-slate-500 border border-gray-200 hover:bg-gray-50"
      }`}
    >
      {children}
    </button>
  );
}

export default function TasksPage() {
  const [actions, setActions] = useState<Action[]>([]);
  const [loading, setLoading] = useState(true);
  const [closeFilter, setCloseFilter] = useState<CloseFilter>("all");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/actions")
      .then((r) => r.json())
      .then((data) => setActions(data.actions ?? []))
      .catch(() => setActions([]))
      .finally(() => setLoading(false));
  }, []);

  const visibleActions = useMemo(() => {
    return actions
      .filter((a) => closeFilter === "all" || closeDateTag(a.expectedClose)?.label === closeFilter)
      .slice()
      .sort((a, b) => (closeDateTag(a.expectedClose)?.rank ?? UNRANKED) - (closeDateTag(b.expectedClose)?.rank ?? UNRANKED));
  }, [actions, closeFilter]);

  return (
    <div className="p-8 max-w-4xl mx-auto min-h-full bg-[#F5F6F8]">
      <div className="flex items-center gap-2 mb-6">
        <CheckSquare size={22} className="text-sky-600" />
        <h1 className="text-2xl font-bold text-slate-900">Tasks</h1>
      </div>

      {loading ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : (
        <>
          <div className="flex flex-col gap-2 mb-5">
            <div className="flex flex-wrap items-center gap-2">
              {CLOSE_FILTERS.map((f) => (
                <FilterPill key={f} active={closeFilter === f} onClick={() => setCloseFilter(f)}>
                  {f === "all" ? "all" : f}
                </FilterPill>
              ))}
            </div>
          </div>

          <div className="flex flex-col gap-3">
            {visibleActions.length === 0 && (
              <p className="text-sm text-slate-500">No actions match this filter.</p>
            )}
            {visibleActions.map((a) => {
              const expanded = expandedId === a.actionId;
              const tag = closeDateTag(a.expectedClose);
              return (
                <div
                  key={a.actionId}
                  className="bg-white rounded-2xl border border-gray-200 shadow-sm p-5 flex flex-col gap-2"
                >
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">{a.action}</h3>
                    <div className="flex items-center gap-2 shrink-0">
                      {tag && (
                        <span className={`text-[11px] font-medium px-2 py-0.5 rounded-full ${tag.className}`}>
                          {tag.label}
                        </span>
                      )}
                      <button
                        onClick={() => setExpandedId(expanded ? null : a.actionId)}
                        className="text-xs font-medium text-sky-600"
                      >
                        Why?
                      </button>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500 mt-1">
                    <span>{a.account || a.deal}</span>
                    <span>Deal: {a.deal}</span>
                    <span>Owner: {a.owner}</span>
                  </div>
                  {expanded && (
                    <div className="mt-1 text-xs text-slate-600 leading-snug bg-gray-50 rounded-md px-3 py-2">
                      <DealEmailSignal opportunityId={a.opportunityId} />
                      <p>{a.whyNow}</p>
                      {a.notes && <p className="mt-1 text-slate-500">{a.notes}</p>}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
