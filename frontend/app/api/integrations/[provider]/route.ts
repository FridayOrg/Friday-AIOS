import { createHash, randomBytes } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";
import { adminSession, cookieOptions } from "@/lib/connectorSession";

type Context = { params: Promise<{ provider: string }> };
const providers = ["gmail", "calendar", "fathom", "hubspot", "outlook"];
const origin = process.env.CONNECTOR_ORIGIN?.replace(/\/$/, "");
const backend = process.env.FRIDAY_API_URL ?? "http://localhost:8000";
const error = (message: string, status = 400) => NextResponse.json({ error: message }, { status });

async function call(provider: string, body: Record<string, unknown>) {
  const res = await fetch(backend + "/integrations/" + provider, {
    method: "POST", cache: "no-store", redirect: "error",
    headers: { "Content-Type": "application/json", "X-Connector-Secret": process.env.CONNECTOR_SECRET! },
    body: JSON.stringify(body),
  });
  if (!res.ok && body.action === "workspace") {
    const result = await res.json().catch(() => null);
    return { problem: typeof result?.detail === "string" ? result.detail : "Outlook request failed." };
  }
  if (!res.ok) throw new Error("Integration request failed");
  return res.json();
}

export async function POST(req: NextRequest, { params }: Context) {
  if (!origin || !process.env.CONNECTOR_SECRET) return error("Connector server setup required.", 503);
  if (req.headers.get("origin") !== origin) return error("Open Settings at " + origin, 403);
  const session = adminSession(req);
  if (!session) return error("Sign in again as an administrator to manage integrations.", 403);
  const { provider } = await params;
  try {
    if (provider === "status") return NextResponse.json(await call(provider, {}));
    if (!providers.includes(provider)) return error("Unknown provider.");
    const { action, payload } = await req.json();
    if (provider === "outlook" && action === "workspace") {
      const result = await call(provider, { action, payload });
      if (result.problem) return error(result.problem, 502);
      return NextResponse.json(result, { headers: { "Cache-Control": "private, no-store" } });
    }
    if (action === "disconnect") {
      const res = NextResponse.json(await call(provider, { action }));
      res.cookies.delete("friday_oauth");
      return res;
    }
    if (action !== "start") return error("Unknown action.");
    const state = randomBytes(32).toString("hex");
    const verifier = randomBytes(48).toString("base64url");
    const challenge = createHash("sha256").update(verifier).digest("base64url");
    const res = NextResponse.json(await call(provider, { action, state, challenge }));
    if (provider === "outlook") res.cookies.set("friday_pkce", verifier, { ...cookieOptions, maxAge: 600 });
    res.cookies.set("friday_oauth", [session, provider, state].join("."), { ...cookieOptions, maxAge: 600 });
    return res;
  } catch {
    return error("Could not reach connector storage. Check the backend, database and server settings.", 502);
  }
}

export async function GET(req: NextRequest, { params }: Context) {
  const { provider } = await params;
  const session = adminSession(req);
  if (!origin || !session || !providers.includes(provider)) return error("Sign in again to connect.", 403);
  const query = req.nextUrl.searchParams;
  const state = query.get("state");
  const code = query.get("code");
  let result = "expired";
  if (state && req.cookies.get("friday_oauth")?.value === [session, provider, state].join(".")) {
    result = "cancelled";
    if (code && !query.has("error")) {
      try {
        const verifier = req.cookies.get("friday_pkce")?.value;
        if (provider === "outlook" && !verifier) throw new Error("Expired sign-in");
        await call(provider, { action: "finish", code, verifier });
        result = "connected";
      } catch {
        result = "failed";
      }
    }
  }
  const res = NextResponse.redirect(new URL("/settings?tab=integrations&result=" + result, origin));
  res.cookies.delete("friday_pkce");
  res.headers.set("Referrer-Policy", "no-referrer");
  res.cookies.delete("friday_oauth");
  return res;
}
