import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import type { NextRequest, NextResponse } from "next/server";
import { ADMIN_SESSION, AUTH_COOKIE, COOKIE_MAX_AGE_SECONDS } from "./auth";

const name = "friday_connector_admin";
export const cookieOptions = {
  httpOnly: true, sameSite: "lax" as const, path: "/",
  secure: process.env.CONNECTOR_ORIGIN?.startsWith("https://") ?? false,
};

function signature(value: string) {
  return createHmac("sha256", process.env.CONNECTOR_SECRET!).update(value).digest("hex");
}

export function startAdminSession(res: NextResponse) {
  if (!process.env.CONNECTOR_SECRET) return;
  const value = Date.now() + "." + randomBytes(24).toString("hex");
  res.cookies.set(name, value + "." + signature(value), { ...cookieOptions, maxAge: COOKIE_MAX_AGE_SECONDS });
}

export function endAdminSession(res: NextResponse) {
  res.cookies.delete(name);
  res.cookies.delete("friday_oauth");
  res.cookies.delete("friday_pkce");
}

export function adminSession(req: NextRequest) {
  if (!process.env.CONNECTOR_SECRET || req.cookies.get(AUTH_COOKIE)?.value !== ADMIN_SESSION) return;
  const raw = req.cookies.get(name)?.value ?? "";
  const [issued, nonce, mac] = raw.split(".");
  const age = Date.now() - Number(issued);
  if (!(age >= 0 && age < COOKIE_MAX_AGE_SECONDS * 1000) || !/^[a-f0-9]{64}$/.test(mac ?? "")) return;
  if (timingSafeEqual(Buffer.from(signature(issued + "." + nonce)), Buffer.from(mac))) return nonce;
}
