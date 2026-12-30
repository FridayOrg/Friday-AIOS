import { NextRequest, NextResponse } from "next/server";
import { adminSession } from "@/lib/connectorSession";

const backend = process.env.FRIDAY_API_URL ?? "http://localhost:8000";

export async function GET(req: NextRequest) {
  const reply = (status: string, code: number) => NextResponse.json({ status }, { status: code });
  if (!adminSession(req)) return reply("restricted", 403);
  const id = req.nextUrl.searchParams.get("deal");
  if (!id || !/^\d+$/.test(id)) return reply("insufficient_data", 400);
  try {
    const res = await fetch(backend + "/integrations/gmail/deals/" + id, {
      cache: "no-store", redirect: "error",
      headers: { "X-Connector-Secret": process.env.CONNECTOR_SECRET! },
    });
    if (!res.ok) return reply("unavailable", 502);
    return NextResponse.json(await res.json(), { headers: { "Cache-Control": "private, no-store" } });
  } catch {
    return reply("unavailable", 502);
  }
}
