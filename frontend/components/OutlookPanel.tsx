"use client";

import { useState, type FormEvent } from "react";

type View = "inbox" | "calendar";
type Item = {
  id: string;
  subject: string;
  from?: { emailAddress?: { address: string } };
  receivedDateTime?: string;
  bodyPreview?: string;
  start?: { dateTime: string };
  end?: { dateTime: string };
  type?: string;
  isAllDay?: boolean;
  isOrganizer?: boolean;
};
type Listing = { account: string; items: Item[] };
const button = "rounded-lg border border-slate-200 px-3 py-2 hover:bg-slate-50 disabled:opacity-50";
const primary = "rounded-lg bg-blue-700 px-3 py-2 text-white hover:bg-blue-800 disabled:opacity-50";
const field = "block w-full rounded-lg border border-slate-300 bg-white p-2 mt-1";

async function outlook(payload: Record<string, unknown>) {
  const response = await fetch("/api/integrations/outlook", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action: "workspace", payload }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Unable to access Outlook.");
  return data;
}

// Graph returns UTC event times without a suffix. Form fields use browser-local time.
function instant(value: string) {
  return new Date(/Z$|[+-]\d\d:\d\d$/.test(value) ? value : value + "Z");
}
function local(value?: string) {
  if (!value) return "";
  const d = instant(value);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export default function OutlookPanel() {
  const [view, setView] = useState<View>("inbox");
  const [listing, setListing] = useState<Listing>();
  const [editing, setEditing] = useState<Item | "new">();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [opened, setOpened] = useState<{ id: string; text: string }>();
  async function read(id: string) {
    if (opened?.id === id) return setOpened(undefined);
    setBusy(true);
    setNotice("");
    try {
      const result = await outlook({ op: "read", id, account: listing?.account });
      setOpened({ id, text: result.text });
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Unable to open message.");
    } finally {
      setBusy(false);
    }
  }
  const mail = view === "inbox";
  const event = editing === "new" ? undefined : editing;

  async function load(next: View) {
    if (editing && !confirm("Discard the unsaved changes?")) return;
    setEditing(undefined);
    setOpened(undefined);
    setView(next);
    setListing(undefined);
    setBusy(true);
    setNotice("");
    try {
      setListing(await outlook({ op: next }));
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Could not load Outlook.");
    } finally {
      setBusy(false);
    }
  }

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!listing || busy) return;
    const fields = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    const op = mail ? (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") || "draft"
      : event ? "update" : "create";
    if (!mail) {
      fields.start = new Date(fields.start).toISOString();
      fields.end = new Date(fields.end).toISOString();
      if (fields.end <= fields.start) return setNotice("Choose an end time after the start.");
    }
    if (op === "send" && !confirm("Send from " + listing.account + " to " + fields.to + "?")) return;
    if (!mail && !confirm((event ? "Update" : "Create") + " this event in " + listing.account +
      "? Outlook may notify attendees.")) return;
    setBusy(true);
    setNotice("");
    try {
      const result = await outlook({ ...fields, op, account: listing.account, id: event?.id });
      setEditing(undefined);
      setNotice(result.message);
      if (!mail) {
        try { setListing(await outlook({ op: "calendar" })); }
        catch { setNotice(result.message + " Refresh to see the latest calendar."); }
      }
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Check Outlook before trying again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mt-5 text-sm text-slate-800">
      <h3 className="font-semibold">Outlook mail and calendar</h3>
      <div className="my-3 flex flex-wrap gap-2">
        <button disabled={busy} className={listing && mail ? primary : button} onClick={() => load("inbox")}>Inbox</button>
        <button disabled={busy} className={listing && !mail ? primary : button} onClick={() => load("calendar")}>Calendar</button>
        {listing && !editing && <button disabled={busy} className={button} onClick={() => load(view)}>Refresh</button>}
        {listing && !editing && <button disabled={busy} className={primary} onClick={() => { setEditing("new"); setNotice(""); }}>
          {mail ? "New email" : "New event"}
        </button>}
      </div>
      {listing && <p className="break-all font-medium">{listing.account}</p>}
      {!mail && listing && <p className="text-xs text-slate-500">Next 14 days · up to 50 events · {Intl.DateTimeFormat().resolvedOptions().timeZone}</p>}
      <p role="status" className="my-2 text-sky-800">{busy ? "Working…" : notice}</p>
      {editing && <form onSubmit={submit}>
        <fieldset disabled={busy} className="space-y-3 rounded-xl bg-slate-50 p-4">
          {mail && <label className="block">To<input className={field} type="email" multiple required name="to" /></label>}
          <label className="block">Subject<input className={field} name="subject" required maxLength={255} defaultValue={event?.subject} /></label>
          {mail ? <label className="block">Message<textarea className={field} rows={5} name="body" required maxLength={50000} /></label> : <>
            <label className="block">Start<input type="datetime-local" required name="start" className={field} defaultValue={local(event?.start?.dateTime)} /></label>
            <label className="block">End<input type="datetime-local" required name="end" className={field} defaultValue={local(event?.end?.dateTime)} /></label>
            {!event && <label className="block">Attendees (optional, comma-separated)<input className={field} name="attendees" type="email" multiple /></label>}
          </>}
          <div className="flex flex-wrap gap-2">
            {mail && <button className={button} value="draft">Save draft</button>}
            <button className={primary} value="send">{mail ? "Send" : event ? "Update event" : "Schedule"}</button>
            <button className={button} type="button" onClick={() => setEditing(undefined)}>Cancel</button>
          </div>
        </fieldset>
      </form>}
      {!editing && listing && <div className="max-h-96 divide-y divide-slate-100 overflow-auto">
        {!listing.items.length && <p>{mail ? "No inbox messages." : "No upcoming events in this period."}</p>}
        {listing.items.map(item => <article key={item.id} className="break-words py-3">
          <p className="font-medium">{item.subject || "(No subject)"}</p>
          {mail ? <>
            <p className="text-xs text-slate-500">{item.from?.emailAddress?.address} · {item.receivedDateTime && instant(item.receivedDateTime).toLocaleString()}</p>
            <p className="mt-1 whitespace-pre-wrap text-slate-600">{opened?.id === item.id ? opened.text : item.bodyPreview}</p>
            <button disabled={busy} className="mt-2 text-blue-700 underline" onClick={() => read(item.id)}>
              {opened?.id === item.id ? "Collapse" : "Read message"}
            </button>
          </> : item.start && item.end && <>
            <p className="text-slate-600">{instant(item.start.dateTime).toLocaleString()} – {instant(item.end.dateTime).toLocaleString()}</p>
            {item.isOrganizer && !item.isAllDay && item.type === "singleInstance" &&
              <button disabled={busy} className="mt-2 text-blue-700 underline" onClick={() => { setEditing(item); setNotice(""); }}>Edit event</button>}
          </>}
        </article>)}
      </div>}
    </section>
  );
}
