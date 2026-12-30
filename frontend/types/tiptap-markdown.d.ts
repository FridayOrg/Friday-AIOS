import type { MarkdownStorage } from "tiptap-markdown";

// tiptap-markdown ships its own types but doesn't declare the module
// augmentation that makes `editor.storage.markdown` type-check — add it here
// so RichTextEditor.tsx's getMarkdown() doesn't need an `any` cast.
declare module "@tiptap/core" {
  interface Storage {
    markdown: MarkdownStorage;
  }
}
