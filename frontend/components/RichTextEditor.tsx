"use client";

import { useEffect, useImperativeHandle, forwardRef } from "react";
import { useEditor, EditorContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Markdown } from "tiptap-markdown";
import { Bold, Italic, Heading1, Heading2, Heading3, Pilcrow } from "lucide-react";

export interface RichTextEditorHandle {
  /** Current editor content serialized back to Markdown — what gets saved to the .md file. */
  getMarkdown: () => string;
}

// Basic-formatting editor for the Company page's text sections: Bold, Italic,
// Heading 1-3, Normal text — stores/reads Markdown directly, matching the
// Context/*.md files on disk, so there's no separate rich-text storage format
// to keep in sync. Pasting from Word/Docs carries real bold/heading formatting
// through automatically (the browser hands over rich HTML on paste, which
// Tiptap parses into real nodes) — not just plain text.
const RichTextEditor = forwardRef<RichTextEditorHandle, { initialMarkdown: string }>(
  function RichTextEditor({ initialMarkdown }, ref) {
    const editor = useEditor({
      extensions: [StarterKit, Markdown.configure({ html: false })],
      content: initialMarkdown,
      immediatelyRender: false,
      editorProps: {
        attributes: {
          class:
            "min-h-[480px] text-slate-800 focus:outline-none [&_h1]:text-2xl [&_h1]:font-bold [&_h1]:mb-4 [&_h2]:text-lg [&_h2]:font-semibold [&_h2]:mt-6 [&_h2]:mb-2 [&_h3]:text-base [&_h3]:font-semibold [&_h3]:mt-4 [&_h3]:mb-2 [&_p]:text-sm [&_p]:leading-relaxed [&_p]:mb-3 [&_strong]:font-semibold [&_em]:italic [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:list-decimal [&_ol]:pl-5",
        },
      },
    });

    useImperativeHandle(ref, () => ({
      getMarkdown: () => editor?.storage.markdown.getMarkdown() ?? "",
    }));

    // If a different section is loaded into the same mounted editor instance
    // (shouldn't normally happen since the page keys editors per slug, but
    // keeps this component correct on its own).
    useEffect(() => {
      if (editor && editor.storage.markdown.getMarkdown() !== initialMarkdown) {
        editor.commands.setContent(initialMarkdown, { emitUpdate: false });
      }
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [editor]);

    if (!editor) return null;

    const btn = (active: boolean) =>
      `flex items-center justify-center h-8 w-8 rounded-lg transition-colors ${
        active ? "bg-sky-100 text-sky-700" : "text-slate-600 hover:bg-gray-100"
      }`;

    return (
      <div className="border border-gray-300 rounded-xl overflow-hidden">
        <div className="flex items-center gap-1 border-b border-gray-200 bg-gray-50 px-2 py-1.5">
          <button type="button" title="Bold" className={btn(editor.isActive("bold"))} onClick={() => editor.chain().focus().toggleBold().run()}>
            <Bold size={15} />
          </button>
          <button type="button" title="Italic" className={btn(editor.isActive("italic"))} onClick={() => editor.chain().focus().toggleItalic().run()}>
            <Italic size={15} />
          </button>
          <div className="w-px h-5 bg-gray-300 mx-1" />
          <button
            type="button"
            title="Heading 1"
            className={btn(editor.isActive("heading", { level: 1 }))}
            onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()}
          >
            <Heading1 size={15} />
          </button>
          <button
            type="button"
            title="Heading 2"
            className={btn(editor.isActive("heading", { level: 2 }))}
            onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
          >
            <Heading2 size={15} />
          </button>
          <button
            type="button"
            title="Heading 3"
            className={btn(editor.isActive("heading", { level: 3 }))}
            onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}
          >
            <Heading3 size={15} />
          </button>
          <button
            type="button"
            title="Normal text"
            className={btn(editor.isActive("paragraph"))}
            onClick={() => editor.chain().focus().setParagraph().run()}
          >
            <Pilcrow size={15} />
          </button>
        </div>
        <div className="px-4 py-3 max-h-[560px] overflow-y-auto">
          <EditorContent editor={editor} />
        </div>
      </div>
    );
  }
);

export default RichTextEditor;
