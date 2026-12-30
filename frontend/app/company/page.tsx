"use client";

import { useEffect, useRef, useState } from "react";
import { Building2, Pencil, Loader2, Check, Upload, FileText, Keyboard } from "lucide-react";
import ContextDocument from "@/components/ContextDocument";
import RichTextEditor, { RichTextEditorHandle } from "@/components/RichTextEditor";
import { unwrapTemplate } from "@/lib/contextTemplate";

interface UploadInfo {
  filename: string;
  uploadedAt: string;
}

interface ContextFile {
  slug: string;
  title: string;
  content: string;
  uploadInfo: UploadInfo | null;
}

// Kept in sync with EDITABLE_SLUGS in app/api/context/route.ts — Customers and
// Metrics are CRM/revenue-derived, so they stay read-only here to avoid a
// manual edit going stale next to live data.
const EDITABLE_SLUGS = new Set(["company-profile", "products-services", "strategy", "team"]);

export default function CompanyPage() {
  const [files, setFiles] = useState<ContextFile[]>([]);
  const [activeSlug, setActiveSlug] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [canEdit, setCanEdit] = useState(false);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedFlash, setSavedFlash] = useState(false);
  const [uploading, setUploading] = useState(false);

  const editorRef = useRef<RichTextEditorHandle>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  function loadFiles() {
    return fetch("/api/context")
      .then((r) => {
        if (!r.ok) throw new Error(`Server returned ${r.status}`);
        return r.json();
      })
      .then((data) => {
        setFiles(data.files);
        setCanEdit(data.canEdit);
        setActiveSlug((prev) => prev ?? data.files[0]?.slug ?? null);
      });
  }

  useEffect(() => {
    loadFiles()
      .catch(() => setError("Couldn't load company context files. Try refreshing, or check the server logs."))
      .finally(() => setLoading(false));
  }, []);

  const active = files.find((f) => f.slug === activeSlug);
  const isEditable = canEdit && !!active && EDITABLE_SLUGS.has(active.slug);
  const [editorInitial, setEditorInitial] = useState("");

  function startEditing() {
    if (!active) return;
    setEditorInitial(unwrapTemplate(active.slug, active.content));
    setSaveError(null);
    setEditing(true);
  }

  function cancelEditing() {
    setEditing(false);
    setSaveError(null);
  }

  async function save() {
    if (!active) return;
    const body = editorRef.current?.getMarkdown() ?? "";
    setSaving(true);
    setSaveError(null);
    try {
      const res = await fetch("/api/context", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slug: active.slug, content: body }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail ?? "Save failed.");

      await loadFiles();
      setEditing(false);
      setSavedFlash(true);
      setTimeout(() => setSavedFlash(false), 2000);
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : "Couldn't save. Try again.");
    } finally {
      setSaving(false);
    }
  }

  function triggerUpload() {
    fileInputRef.current?.click();
  }

  async function onFileSelected(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ""; // allow re-selecting the same file name next time
    if (!file || !active) return;

    setUploading(true);
    setSaveError(null);
    try {
      const form = new FormData();
      form.append("slug", active.slug);
      form.append("file", file);
      const res = await fetch("/api/context", { method: "POST", body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail ?? "Upload failed.");

      await loadFiles();
      setEditing(false);
      setSavedFlash(true);
      setTimeout(() => setSavedFlash(false), 2000);
    } catch (e) {
      setSaveError(e instanceof Error ? e.message : "Couldn't upload that file. Try again.");
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="p-8 max-w-5xl mx-auto min-h-full bg-[#F5F6F8]">
      <div className="flex items-center gap-2 mb-6">
        <Building2 size={22} className="text-sky-600" />
        <h1 className="text-2xl font-bold text-slate-900">Company</h1>
      </div>

      {loading ? (
        <p className="text-sm text-slate-500">Loading context files…</p>
      ) : error ? (
        <p className="text-sm text-red-600">{error}</p>
      ) : (
        <div className="flex gap-6">
          <nav className="w-48 shrink-0 flex flex-col gap-1">
            {files.map((f) => (
              <button
                key={f.slug}
                onClick={() => {
                  setActiveSlug(f.slug);
                  setEditing(false);
                  setSaveError(null);
                }}
                className={`text-left text-sm rounded-lg px-3 py-2 font-medium transition-colors ${
                  f.slug === activeSlug
                    ? "bg-sky-50 text-sky-700"
                    : "text-slate-600 hover:bg-gray-100"
                }`}
              >
                {f.title}
              </button>
            ))}
          </nav>

          <div className="flex-1 bg-white rounded-2xl border border-gray-200 shadow-sm p-8 min-w-0">
            {active ? (
              <article>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".docx,.md,.txt"
                  className="hidden"
                  onChange={onFileSelected}
                />

                <div className="flex items-center justify-end gap-3 mb-4">
                  {savedFlash && (
                    <span className="flex items-center gap-1 text-sm text-emerald-600">
                      <Check size={14} /> Saved
                    </span>
                  )}
                  {isEditable && !editing && (
                    <>
                      <button
                        onClick={triggerUpload}
                        disabled={uploading}
                        className="flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:bg-gray-100 disabled:opacity-60 rounded-lg px-3 py-1.5 transition-colors"
                      >
                        {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
                        {active.uploadInfo ? "Replace document" : "Upload document"}
                      </button>
                      <button
                        onClick={startEditing}
                        className="flex items-center gap-1.5 text-sm font-medium text-sky-700 hover:bg-sky-50 rounded-lg px-3 py-1.5 transition-colors"
                      >
                        <Pencil size={14} /> Edit
                      </button>
                    </>
                  )}
                </div>

                {saveError && <p className="text-sm text-red-600 mb-3">{saveError}</p>}

                {editing ? (
                  <div className="flex flex-col gap-3">
                    <RichTextEditor key={active.slug} ref={editorRef} initialMarkdown={editorInitial} />
                    <div className="flex items-center gap-2">
                      <button
                        onClick={save}
                        disabled={saving}
                        className="flex items-center gap-1.5 text-sm font-medium text-white bg-sky-600 hover:bg-sky-700 disabled:opacity-60 rounded-lg px-4 py-2 transition-colors"
                      >
                        {saving && <Loader2 size={14} className="animate-spin" />}
                        Save
                      </button>
                      <button
                        onClick={cancelEditing}
                        disabled={saving}
                        className="text-sm font-medium text-slate-600 hover:bg-gray-100 rounded-lg px-4 py-2 transition-colors"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : active.uploadInfo && isEditable ? (
                  <div className="flex flex-col gap-4">
                    <div className="flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-4">
                      <FileText size={20} className="text-sky-600 shrink-0 mt-0.5" />
                      <div className="text-sm text-slate-700">
                        <p className="font-medium text-slate-900">Context taken from: {active.uploadInfo.filename}</p>
                        <p className="text-slate-500 mt-0.5">
                          Uploaded {new Date(active.uploadInfo.uploadedAt).toLocaleString()}
                        </p>
                      </div>
                    </div>
                    <button
                      onClick={startEditing}
                      className="flex items-center gap-1.5 text-sm font-medium text-slate-500 hover:text-slate-700 self-start"
                    >
                      <Keyboard size={14} /> Switch to typing instead
                    </button>
                  </div>
                ) : (
                  <ContextDocument text={active.content} />
                )}
              </article>
            ) : (
              <p className="text-sm text-slate-500">No context files found.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
