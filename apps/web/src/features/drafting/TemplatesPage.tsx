"use client";

import { useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, LinesSkeleton, SectionTitle } from "@/components/ui";
import { type ApiError, apiDownload, apiSend, fetcher } from "@/lib/api";
import type { BidDocument, BidTemplate } from "@/lib/types";
import { DraftEditor } from "./BidDocuments";

function fileName(title: string, ext: string) {
  return `${title.replace(/[^A-Za-z0-9 ._()-]+/g, "").trim().slice(0, 80) || "document"}.${ext}`;
}

export function TemplatesPage() {
  const { data: templates, error } = useSWR<BidTemplate[], ApiError>("templates", fetcher);
  const { data: docs, mutate } = useSWR<BidDocument[], ApiError>("bid-documents", fetcher);
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [editing, setEditing] = useState<BidDocument | null>(null);

  async function run(label: string, fn: () => Promise<unknown>) {
    setBusy(label);
    setActionError(null);
    try {
      await fn();
    } catch (e) {
      setActionError((e as ApiError).detail);
    } finally {
      setBusy(null);
    }
  }

  if (error) return <ErrorPanel message={error.detail} />;
  if (!templates) {
    return (
      <Card>
        <LinesSkeleton label="Loading templates" lines={6} />
      </Card>
    );
  }
  const categories = [...new Set(templates.map((t) => t.category))];

  return (
    <div className="space-y-6">
      {actionError && <ErrorPanel message={actionError} />}
      {docs && docs.length > 0 && (
        <Card className="sm:p-7">
          <SectionTitle title="Your documents" description="Filled from the company profile. Review, then download as PDF or Word." />
          <ul className="mt-4 divide-y divide-line-soft border-y border-line-soft">
            {docs.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <div className="font-medium text-ink">{d.title}</div>
                  <div className="mt-1 flex gap-1.5">
                    {d.status === "final" ? <Badge tone="green">Final</Badge> : <Badge tone="slate">Draft</Badge>}
                    {d.blanks > 0 && <Badge tone="amber">{`${d.blanks} blank${d.blanks === 1 ? "" : "s"} to fill`}</Badge>}
                  </div>
                </div>
                <div className="flex gap-1.5">
                  <Button size="sm" variant="secondary" onClick={() => setEditing(d)}>
                    Review
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => run(`pdf:${d.id}`, () => apiDownload(`bid-documents/${d.id}/file?format=pdf`, fileName(d.title, "pdf")))}>
                    PDF
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => run(`docx:${d.id}`, () => apiDownload(`bid-documents/${d.id}/file?format=docx`, fileName(d.title, "docx")))}>
                    Word
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="hover:bg-red-50 hover:text-bad"
                    onClick={() => {
                      if (!window.confirm(`Remove "${d.title}"?`)) return;
                      void run(`rm:${d.id}`, async () => {
                        await apiSend("DELETE", `bid-documents/${d.id}`);
                        if (editing?.id === d.id) setEditing(null);
                        await mutate();
                      });
                    }}
                  >
                    Remove
                  </Button>
                </div>
              </li>
            ))}
          </ul>
          {editing && (
            <DraftEditor
              key={editing.id}
              doc={editing}
              onClose={() => setEditing(null)}
              onSaved={async (doc) => {
                setEditing(doc);
                await mutate();
              }}
            />
          )}
        </Card>
      )}
      {categories.map((category) => (
        <Card key={category} className="sm:p-7">
          <SectionTitle title={`${category}s`} />
          <ul className="mt-4 divide-y divide-line-soft">
            {templates
              .filter((t) => t.category === category)
              .map((t) => (
                <li key={t.key} className="flex flex-wrap items-start justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <div className="font-medium text-ink">{t.title}</div>
                    <div className="mt-0.5 text-[13px] text-ink-2">{t.description}</div>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy !== null}
                    onClick={() =>
                      run(`new:${t.key}`, async () => {
                        const doc = await apiSend<BidDocument>("POST", "bid-documents", { template_key: t.key });
                        await mutate();
                        setEditing(doc);
                      })
                    }
                  >
                    {busy === `new:${t.key}` ? "Filling…" : "Fill from profile"}
                  </Button>
                </li>
              ))}
          </ul>
        </Card>
      ))}
    </div>
  );
}
