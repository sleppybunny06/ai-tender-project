"use client";

import { useState } from "react";
import type { ItemSource } from "@/lib/types";

/** "p. 2 · bid.pdf": shows the quoted lines the item was read from. Nothing when there is no page. */
export function SourceButton({ file, page, snippet }: { file: ItemSource | null; page: number | null; snippet: string | null }) {
  const [open, setOpen] = useState(false);
  if (!page) return null;
  return (
    <div className="min-w-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="max-w-full truncate rounded-md px-1.5 py-0.5 text-left text-[12px] text-ink-2 underline decoration-line-strong underline-offset-2 transition-colors hover:bg-muted hover:text-ink"
      >
        {file ? `p. ${page} · ${file.filename}` : `p. ${page}`}
      </button>
      {open && snippet && (
        <blockquote className="mt-1.5 whitespace-pre-wrap break-words border-l-2 border-line-strong pl-3 text-[12.5px] leading-relaxed text-ink-2">
          {snippet}
        </blockquote>
      )}
    </div>
  );
}
