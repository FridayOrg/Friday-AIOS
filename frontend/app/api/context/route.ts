import { NextRequest, NextResponse } from "next/server";
import { adminSession } from "@/lib/connectorSession";
import { sectionTitle, wrapWithTemplate } from "@/lib/contextTemplate";

const backend = process.env.FRIDAY_API_URL ?? "http://localhost:8000";
const secret = process.env.CONNECTOR_SECRET;
const headers = { "X-Connector-Secret": secret ?? "", "Content-Type": "application/json" };
const editable = new Set(["company-profile", "products-services", "strategy", "team"]);
const error = (detail: string, status = 400) => NextResponse.json({ status: "error", detail }, { status });

export async function GET(req: NextRequest) {
  try {
    const response = await fetch(backend + "/context/company", { headers, cache: "no-store", redirect: "error" });
    if (!response.ok) return error("Could not load company context.", 502);
    const { files } = await response.json();
    return NextResponse.json({
      canEdit: !!adminSession(req),
      files: files.map((file: { slug: string }) => ({ ...file, title: sectionTitle(file.slug) })),
    }, { headers: { "Cache-Control": "private, no-store" } });
  } catch {
    return error("Could not reach the company context service.", 502);
  }
}

export async function POST(req: NextRequest) {
  if (!adminSession(req) || req.headers.get("origin") !== process.env.CONNECTOR_ORIGIN?.replace(/\/$/, "")) {
    return error("Sign in again as an administrator to edit company context.", 403);
  }
  let slug, content, filename;
  try {
    if (req.headers.get("content-type")?.includes("multipart/form-data")) {
      const form = await req.formData();
      slug = form.get("slug");
      const file = form.get("file");
      if (!(file instanceof File)) return error("Choose a file.");
      if (file.size > 5 * 1024 * 1024) return error("Choose a file under 5 MB.", 413);
      filename = file.name;
      if (/\.docx$/i.test(filename)) {
        const mammoth = (await import("mammoth")).default;
        content = (await mammoth.extractRawText({ buffer: Buffer.from(await file.arrayBuffer()) })).value;
      } else if (/\.(md|txt)$/i.test(filename)) {
        content = await file.text();
      } else return error("Choose a Word (.docx), Markdown or text file.");
    } else {
      ({ slug, content } = await req.json());
    }
  } catch {
    return error("Could not read that document. Check the file and try again.");
  }
  if (typeof slug !== "string" || !editable.has(slug)) return error("Unknown company section.");
  if (typeof content !== "string" || !content.trim()) return error("Enter text or choose a document containing text.");
  const wrapped = wrapWithTemplate(slug, content);
  if (wrapped.length > 100000) return error("Please shorten the section to under 100,000 characters.", 413);
  try {
    const response = await fetch(backend + "/context/company/" + slug, {
      method: "PUT", headers, redirect: "error", body: JSON.stringify({ content: wrapped, filename }),
    });
    if (response.ok) return NextResponse.json(await response.json());
  } catch {
    return error("Could not confirm the save. Check your connection and try again.", 502);
  }
  return error("Friday could not save this section. Please try again.", 502);
}
