"use client";

import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";

type Signal = {
  status: string;
  email?: {
    direction: "Incoming" | "Outgoing";
    subject: string;
    sender: string;
    recipient: string;
    timestamp: string;
    snippet: string;
    reason: string;
    url: string;
  };
};

const messages: Record<string, string> = {
  empty: "No matching emails in the last 90 days.",
  limited: "No match in the messages checked. Older results may be available.",
  disconnected: "Gmail needs to be connected again in Settings.",
  unavailable: "Could not check Gmail right now. Reopen this panel to retry.",
  insufficient_data: "This deal doesn’t have enough details to search Gmail.",
  crm_error: "Could not load the HubSpot deal or its contacts.",
  restricted: "Sign in as an administrator to view email details.",
};

export default function DealEmailSignal({ opportunityId, compact = false }: { opportunityId: string; compact?: boolean }) {
  const id = opportunityId?.match(/^HS-(\d+)$/)?.[1];
  const [result, setResult] = useState<{ id: string; data: Signal }>();
  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    fetch("/api/actions/email?deal=" + id, { signal: controller.signal, cache: "no-store" })
      .then(res => res.json())
      .then(data => { if (!controller.signal.aborted) setResult({ id, data }); })
      .catch(() => { if (!controller.signal.aborted) setResult({ id, data: { status: "unavailable" } }); });
    return () => controller.abort();
  }, [id]);
  if (!id) return null;
  const data = result?.id === id ? result.data : undefined;
  const mail = data?.email;
  const statusText = data ? messages[data.status] ?? messages.unavailable : "Checking the last 90 days in Gmail…";
  if (compact) {
    return (
      <p className="line-clamp-2 break-words" role="status">
        <span className="font-medium text-slate-700">Email signal: </span>
        {mail ? mail.snippet || mail.subject : statusText}
      </p>
    );
  }
  return (
    <div className="my-2 space-y-1 break-words rounded-md border border-slate-200 bg-white p-2.5 text-xs text-slate-600">
      <div className="flex flex-wrap items-center gap-2">
        <strong className="font-semibold text-slate-800">Email signal</strong>
        {mail && <>
          <span className="rounded bg-sky-50 px-1.5 py-0.5 text-sky-800">{mail.direction}</span>
          <time dateTime={mail.timestamp}>{new Date(mail.timestamp).toLocaleString(undefined, {
            dateStyle: "medium", timeStyle: "short",
          })}</time>
        </>}
      </div>
      {mail ? <>
        <p className="font-medium text-slate-900">{mail.subject}</p>
        <p>From {mail.sender || "Unknown"} → {mail.recipient || "Undisclosed"}</p>
        {mail.snippet && <p>{mail.snippet}</p>}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <span>Matched by {mail.reason.toLowerCase()}</span>
          {mail.url.startsWith("https://mail.google.com/") &&
            <a href={mail.url} target="_blank" rel="noopener noreferrer"
               className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline">
              Open in Gmail <ExternalLink size={12} />
            </a>}
        </div>
      </> : <p role="status">{statusText}</p>}
    </div>
  );
}
