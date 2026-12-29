"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import OutlookPanel from "./OutlookPanel";
import { Mail } from "lucide-react";
import { siGooglecalendar, siHubspot } from "simple-icons";

interface Integration {
  key: string;
  name: string;
  description: string;
  owner: string;
  /** Simple Icons brand mark (hex color + SVG path), for integrations without
   *  a supplied logo file. */
  icon?: { hex: string; path: string };
  /** Supplied logo image (public/logos/*) — these already come as a complete,
   *  colored square tile, so they're rendered full-bleed rather than placed
   *  on top of the white icon tile the Simple Icons glyphs use below. */
  imageSrc?: string;
}

const INTEGRATIONS: Integration[] = [
  {
    key: "gmail",
    name: "Gmail",
    description: "Draft replies, flag urgent emails, and send with your approval",
    owner: "Google",
    imageSrc: "/logos/gmail.png",
  },
  {
    key: "calendar",
    name: "Google Calendar",
    description: "Pull today's meetings and surface what needs attention",
    owner: "Google",
    icon: siGooglecalendar,
  },
  {
    key: "outlook",
    name: "Microsoft Outlook",
    description: "Read, draft and send email, and manage calendar events with one Microsoft account.",
    owner: "Microsoft",
  },
  {
    key: "hubspot",
    name: "HubSpot",
    description: "Pipeline, deals, and revenue priorities",
    owner: "HubSpot",
    icon: siHubspot,
  },
  {
    key: "fathom",
    name: "Fathom",
    description: "Meeting summaries and action items",
    owner: "Fathom",
    imageSrc: "/logos/fathom.png",
  },
];

function IntegrationIcon({ integration }: { integration: Integration }) {
  if (integration.key === "outlook") {
    return <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-blue-600 text-white"><Mail size={21} /></div>;
  }
  if (integration.imageSrc) {
    return (
      <div className="h-9 w-9 rounded-lg overflow-hidden shrink-0">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={integration.imageSrc} alt={`${integration.name} logo`} className="h-full w-full object-cover" />
      </div>
    );
  }
  if (integration.icon) {
    return (
      <div className="h-9 w-9 rounded-lg border border-gray-200 bg-white flex items-center justify-center shrink-0">
        <svg viewBox="0 0 24 24" width={18} height={18} fill={`#${integration.icon.hex}`}>
          <path d={integration.icon.path} />
        </svg>
      </div>
    );
  }
  return (
    <div className="h-9 w-9 rounded-lg bg-slate-700 text-white flex items-center justify-center text-sm font-bold shrink-0">
      {integration.name.charAt(0)}
    </div>
  );
}

type Connection = { status: "Environment" | "Connected" | "Disconnected" | "Reconnect"; ready: boolean };
const notices: Record<string, string> = {
  connected: "Successfully connected.",
  expired: "Connection request expired. Please try again.",
  cancelled: "Authorization cancelled. Your previous connection is unchanged.",
  failed: "Could not authorize. Check the app credentials, redirect URL and requested permissions.",
};

async function request(key: string, action = "status") {
  const response = await fetch("/api/integrations/" + key, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Unable to manage integrations.");
  return data;
}

export default function IntegrationsPanel() {
  const query = useSearchParams();
  const [connections, setConnections] = useState<Record<string, Connection>>({});
  const [message, setMessage] = useState(() => {
    const result = query.get("result") ?? "";
    return Object.hasOwn(notices, result) ? notices[result] : "";
  });
  const [origin] = useState(() => typeof window === "undefined" ? "" : window.location.origin);
  const [busy, setBusy] = useState("status");
  useEffect(() => {
    let active = true;
    request("status").then(data => { if (active) setConnections(data); })
      .catch(error => { if (active) setMessage(error.message); })
      .finally(() => { if (active) setBusy(""); });
    return () => { active = false; };
  }, []);

  async function change(item: Integration, action: "start" | "disconnect") {
    if (action === "disconnect" && !confirm("Disconnect " + item.name + " for this workspace? Existing imports will remain. You will need OAuth to reconnect.")) return;
    setBusy(item.key);
    setMessage("");
    try {
      const result = await request(item.key, action);
      if (action === "start") {
        window.location.assign(result.url);
        return;
      }
      setConnections(prev => ({ ...prev, [item.key]: { ...prev[item.key], status: "Disconnected" } }));
      setMessage(item.name + " disconnected from this workspace.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Connection failed.");
    }
    setBusy("");
  }

  return (
    <section>
      <h2 className="font-semibold text-lg text-slate-900">Integrations</h2>
      <p className="mt-1 text-sm text-slate-500">Connections are shared across this workspace. Environment credentials remain in use until replaced or disconnected.</p>
      {message && <p role="status" className="my-3 rounded-lg bg-sky-50 p-3 text-sm text-sky-900">{message}</p>}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-x-8">
        {INTEGRATIONS.map(item => {
          const connection = connections[item.key];
          const linked = connection && connection.status !== "Disconnected";
          const status = connection?.status ?? (busy ? "Checking?" : "Unavailable");
          return (
            <div key={item.key} className="flex items-start gap-3 py-5 border-b border-gray-100">
              <IntegrationIcon integration={item} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold text-slate-900">{item.name}</h3>
                  <span className={"text-xs rounded-full px-2 py-1 " + (status === "Connected" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600")}>{status}</span>
                </div>
                <p className="text-sm text-slate-500 mt-1">{item.description}</p>
                {connection && !connection.ready && (
                  <details className="mt-2 text-xs text-amber-800">
                    <summary className="cursor-pointer">{item.owner} OAuth setup required</summary>
                    <p className="mt-2">Register this redirect URL and add the app credentials to the backend. See CONNECTORS.md.</p>
                    <code className="block mt-1 break-all select-all">{origin}/api/integrations/{item.key}</code>
                  </details>
                )}
                {connection && <div className="flex flex-wrap gap-3 mt-3">
                  <button disabled={!!busy || !connection.ready} onClick={() => change(item, "start")}
                    className="text-xs font-medium bg-sky-700 text-white px-3 py-2 rounded-lg disabled:opacity-50">
                    {busy === item.key ? "Working?" : linked && status !== "Environment" ? "Reconnect" : "Connect"}
                  </button>
                  {linked && <button disabled={!!busy} onClick={() => change(item, "disconnect")}
                    className="text-xs text-red-700 hover:underline disabled:opacity-50">Disconnect</button>}
                </div>}
              </div>
            </div>
          );
        })}
      </div>
      {connections.outlook?.status === "Connected" && <OutlookPanel />}
    </section>
  );
}
