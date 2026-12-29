import { endAdminSession } from "@/lib/connectorSession";
import { NextResponse } from "next/server";
import { AUTH_COOKIE } from "@/lib/auth";

export async function POST() {
  const res = NextResponse.json({ status: "ok" });
  res.cookies.set(AUTH_COOKIE, "", { path: "/", maxAge: 0 });
  endAdminSession(res);
  return res;
}
