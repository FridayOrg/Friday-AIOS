// Fixed, non-editable header/footer wrapped around each editable Company
// section's body. Keeps every section's file in a consistent shape without
// needing a rich-text editor that can "lock" parts of one text box — the
// editor only ever sees/edits the body; the header and footer are composed
// back on around it whenever it's saved (typed or uploaded).
//
// COMPANY_NAME is hardcoded for now — becomes a per-account setting once
// multi-tenant onboarding exists, at which point this fills in from that
// instead of a literal string.
const COMPANY_NAME = "BookMySales.ai";

const TITLES: Record<string, string> = {
  "company-profile": "Company Profile",
  "products-services": "Products & Services",
  strategy: "Strategy",
  team: "Team",
};

const FOOTERS: Record<string, string> = {
  "company-profile":
    `This document describes ${COMPANY_NAME} as a company, its vision, mission, what it does, who it serves, and how it operates. Team-specific and client-specific information are covered in separate context files.`,
  "products-services":
    `This document describes ${COMPANY_NAME}'s products and services — what it sells and how delivery works. Company-wide and team-specific information are covered in separate context files.`,
  strategy:
    `This document describes ${COMPANY_NAME}'s current strategic priorities and what it is deliberately not chasing yet. Company-wide and team-specific information are covered in separate context files.`,
  team:
    `This document describes ${COMPANY_NAME}'s team — who's on it and what each person is responsible for. Company-wide and strategic information are covered in separate context files.`,
};

export function sectionTitle(slug: string): string {
  return TITLES[slug] ?? slug;
}

function header(slug: string): string {
  return `# ${COMPANY_NAME}: ${sectionTitle(slug)}`;
}

function footer(slug: string): string {
  return FOOTERS[slug] ?? "";
}

/** Wraps a typed/uploaded body with this section's fixed header and footer
 *  before it's written to disk. */
export function wrapWithTemplate(slug: string, body: string): string {
  const trimmedBody = body.trim();
  return `${header(slug)}\n\n${trimmedBody}\n\n---\n\n${footer(slug)}\n`;
}

/** Strips this section's fixed header/footer back off so the editor only
 *  ever shows the editable body. Falls back to returning the content
 *  unchanged if it doesn't match the expected wrapper (e.g. content saved
 *  before this template existed) — it gets re-wrapped correctly on next save. */
export function unwrapTemplate(slug: string, content: string): string {
  const h = header(slug);
  const f = footer(slug);
  let body = content;

  if (body.startsWith(h)) {
    body = body.slice(h.length);
  }
  const footerIdx = f ? body.lastIndexOf(`---\n\n${f}`) : -1;
  if (footerIdx !== -1) {
    body = body.slice(0, footerIdx);
  }
  return body.trim();
}
