"use client";

import Link from "next/link";
import { useEffect, useId, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, Input, LinesSkeleton, SectionTitle, Textarea, cx } from "@/components/ui";
import { Tabs } from "@/components/Tabs";
import { type ApiError, apiBlob, apiDownload, apiSend, fetcher } from "@/lib/api";
import { goTo } from "@/lib/navigate";
import type { AiFill, BidDocument, BidDocuments as BidDocumentsData } from "@/lib/types";
import { BidResponse } from "./BidResponse";
import { DocumentPreview } from "./DocumentPreview";
import { useFileUrl, useSignatureImages } from "@/features/company/signatureImages";
import { FormAnalysis } from "./FormAnalysis";

const SOURCE_LABEL: Record<BidDocument["source"], string> = { template: "Template", tender_form: "Tender form", ai: "Filled by AI", annexure: "Annexure" };

export function fileName(title: string, ext: string) {
  return `${title.replace(/[^A-Za-z0-9 ._()-]+/g, "").trim().slice(0, 80) || "document"}.${ext}`;
}

/** The bid's letters, declarations and forms: suggested, drafted from the profile, edited, downloaded. */
export function BidDocuments({ tenderId, portalRef }: { tenderId: string; portalRef?: string }) {
  const key = `tenders/${encodeURIComponent(tenderId)}/bid-documents`;
  const { data, error, mutate } = useSWR<BidDocumentsData, ApiError>(key, fetcher);
  const [busy, setBusy] = useState<string | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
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

  const prepareAll = () =>
    run("prepare", async () => {
      const next = await apiSend<BidDocumentsData>("POST", `${key}/prepare`);
      await mutate(next, { revalidate: false });
    });
  const draft = (body: { template_key?: string; extracted_item_id?: string }, label: string) =>
    run(label, async () => {
      await apiSend<BidDocument>("POST", key, body);
      await mutate();
    });
  const remove = (doc: BidDocument) => {
    if (!window.confirm(`Remove the draft "${doc.title}"?`)) return;
    void run(`remove:${doc.id}`, async () => {
      await apiSend("DELETE", `bid-documents/${encodeURIComponent(doc.id)}`);
      if (editing?.id === doc.id) setEditing(null);
      await mutate();
    });
  };
  const download = (doc: BidDocument, format: "pdf" | "docx") =>
    run(`${format}:${doc.id}`, () => apiDownload(`bid-documents/${encodeURIComponent(doc.id)}/file?format=${format}`, fileName(doc.title, format)));
  const fillForm = (extractedItemId: string) =>
    run(`form:${extractedItemId}`, async () => {
      const a = await apiSend<{ id: string }>("POST", `tenders/${encodeURIComponent(tenderId)}/annexures/from-item/${encodeURIComponent(extractedItemId)}`);
      goTo(`/annexures/${a.id}`);
    });
  const pack = () => run("pack", () => apiDownload(`tenders/${encodeURIComponent(tenderId)}/bid-pack`, fileName(`Bid pack ${portalRef ?? ""}`, "zip")));

  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;
  if (!data) {
    return (
      <Card className="sm:p-7">
        <LinesSkeleton label="Loading bid documents" lines={4} />
      </Card>
    );
  }

  const toDraft = data.suggestions.filter((s) => !s.drafted).length + data.forms.filter((f) => !f.drafted).length;
  const withBlanks = data.drafts.filter((d) => d.blanks > 0 && d.status !== "final" && d.source !== "annexure");
  const fillAll = () =>
    run("fill-all", async () => {
      const failed: string[] = [];
      for (const d of withBlanks) {
        setProgress(`Filling “${d.title}”…`);
        try {
          await apiSend<BidDocument>("POST", `bid-documents/${encodeURIComponent(d.id)}/fill-blanks`);
        } catch (e) {
          failed.push(`${d.title}: ${(e as ApiError).detail}`);
        }
      }
      setProgress(null);
      await mutate();
      if (failed.length) throw { detail: `Some blanks could not be filled. ${failed.join(" ")}` } as ApiError;
    });
  const missingImages = (["letterhead", "signature", "seal"] as const).filter((k) => !data.images[k]);

  return (
    <Card className="sm:p-7">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <SectionTitle
          title="Bid documents"
          description="Letters, declarations and forms for this bid, filled from the company profile and the tender. Review each one, fill any blanks, mark it final, then download the bid pack."
        />
        <div className="flex flex-wrap gap-2">
          {data.ai && withBlanks.length > 0 && (
            <Button variant="secondary" onClick={fillAll} disabled={busy !== null}>
              {busy === "fill-all" ? progress ?? "Filling…" : `Fill blanks with AI (${withBlanks.length})`}
            </Button>
          )}
          {toDraft > 0 && (
            <Button onClick={prepareAll} disabled={busy !== null}>
              {busy === "prepare" ? "Preparing…" : `Prepare all (${toDraft})`}
            </Button>
          )}
          <Button variant="secondary" onClick={pack} disabled={busy !== null || data.drafts.length === 0}>
            {busy === "pack" ? "Building…" : "Download bid pack (ZIP)"}
          </Button>
        </div>
      </div>

      <div className="mt-4 space-y-1.5 text-[12.5px] text-ink-2">
        <p>
          The tender&apos;s own forms (annexures) are read, matched to your company&apos;s details and filled step by step on their own page; anything it can&apos;t find is left as a highlighted blank.
        </p>
        {missingImages.length > 0 && (
          <p>
            To print your {missingImages.join(", ").replace("seal", "company seal")} on the forms, add {missingImages.length === 1 ? "it" : "them"} on the{" "}
            <Link href="/company" className="underline underline-offset-2 hover:text-ink">
              Company page
            </Link>{" "}
            (signatures and seal) or as a Letterhead image in{" "}
            <Link href="/library" className="underline underline-offset-2 hover:text-ink">
              Company documents
            </Link>
            .
          </p>
        )}
      </div>

      {actionError && (
        <p role="alert" className="mt-4 text-[13px] text-bad">
          {actionError}
        </p>
      )}

      {data.drafts.length > 0 && (
        <ul className="mt-6 divide-y divide-line-soft border-y border-line-soft">
          {data.drafts.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div className="min-w-0">
                <div className="font-medium tracking-[-0.01em] text-ink">{d.title}</div>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  <Badge tone={d.source === "ai" ? "blue" : "grey"}>{SOURCE_LABEL[d.source]}</Badge>
                  {d.status === "final" ? <Badge tone="green">Final</Badge> : <Badge tone="slate">Draft</Badge>}
                  {(d.ai_fills?.length ?? 0) > 0 && <Badge tone="blue">{`${d.ai_fills!.length} filled by AI: check`}</Badge>}
                  {d.blanks > 0 && <Badge tone="amber">{`${d.blanks} blank${d.blanks === 1 ? "" : "s"} to fill`}</Badge>}
                </div>
              </div>
              <div className="flex flex-wrap justify-end gap-1.5">
                <Button size="sm" variant="secondary" onClick={() => setEditing(d)} aria-label={`Review ${d.title}`}>
                  Review
                </Button>
                <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => download(d, "pdf")} aria-label={`Download ${d.title} as PDF`}>
                  {busy === `pdf:${d.id}` ? "…" : "PDF"}
                </Button>
                <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => download(d, "docx")} aria-label={`Download ${d.title} as Word`}>
                  {busy === `docx:${d.id}` ? "…" : "Word"}
                </Button>
                <Button size="sm" variant="ghost" className="hover:bg-red-50 hover:text-bad" onClick={() => remove(d)} aria-label={`Remove ${d.title}`}>
                  Remove
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {editing && (
        <DraftEditor
          key={editing.id}
          doc={editing}
          ai={data.ai}
          onClose={() => setEditing(null)}
          onSaved={async (doc) => {
            setEditing(doc);
            await mutate();
          }}
        />
      )}

      <div className="mt-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-[13px] font-medium text-ink">The tender&apos;s annexures</h3>
          <Link href={`/annexures?tender_id=${encodeURIComponent(tenderId)}`} className="text-[12.5px] text-ink-2 underline underline-offset-2 hover:text-ink">
            Upload annexure
          </Link>
        </div>
        {data.forms.length === 0 ? (
          <p className="mt-2 text-[12.5px] text-ink-2">No forms found in the tender&apos;s documents. Upload an annexure to fill it.</p>
        ) : (
          <ul className="mt-2 space-y-4">
            {data.forms.map((f) => (
              <li key={f.extracted_item_id} className="space-y-2">
                <div className="flex items-start justify-between gap-3 text-[13px]">
                  <span className="text-ink-2">
                    <span className="text-ink">{f.title}</span>
                    {f.filename ? ` · ${f.filename}${f.page ? `, page ${f.page}` : ""}` : ""}
                  </span>
                  {f.annexure_id ? (
                    <Link href={`/annexures/${f.annexure_id}`} aria-label={`Open ${f.title}`} className="shrink-0 text-[12.5px] font-medium text-accent hover:underline">
                      Open
                    </Link>
                  ) : (
                    <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => fillForm(f.extracted_item_id)} aria-label={`Fill ${f.title}`}>
                      {busy === `form:${f.extracted_item_id}` ? "Starting…" : "Fill this annexure"}
                    </Button>
                  )}
                </div>
                {data.ai && <FormAnalysis tenderId={tenderId} itemId={f.extracted_item_id} title={f.title} />}
              </li>
            ))}
          </ul>
        )}
      </div>

      {data.ai && (
        <div className="mt-6">
          <BidResponse
            tenderId={tenderId}
            onCreated={async () => {
              await mutate();
            }}
            onReview={setEditing}
          />
        </div>
      )}

      {data.suggestions.some((s) => !s.drafted) && (
        <div className="mt-6 grid gap-6 lg:grid-cols-2">
          {data.suggestions.some((s) => !s.drafted) && (
            <div>
              <h3 className="text-[13px] font-medium text-ink">Suggested from the template library</h3>
              <ul className="mt-2 space-y-2">
                {data.suggestions
                  .filter((s) => !s.drafted)
                  .map((s) => (
                    <li key={s.template_key} className="flex items-start justify-between gap-3 text-[13px]">
                      <span className="text-ink-2">
                        <span className="text-ink">{s.title}</span> · {s.reason}
                      </span>
                      <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => draft({ template_key: s.template_key }, `tpl:${s.template_key}`)}>
                        {busy === `tpl:${s.template_key}` ? "Drafting…" : "Draft"}
                      </Button>
                    </li>
                  ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

export function DraftEditor({ doc, onClose, onSaved, ai = false }: { doc: BidDocument; onClose: () => void; onSaved: (doc: BidDocument) => void | Promise<void>; ai?: boolean }) {
  const id = useId();
  const [title, setTitle] = useState(doc.title);
  const [body, setBody] = useState(doc.body);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<"document" | "edit" | "pdf">("document");
  const { picked } = useSignatureImages();
  const images = {
    letterhead: useFileUrl(picked?.letterhead?.stored_file_id),
    signature: useFileUrl(picked?.signatory?.stored_file_id),
    seal: useFileUrl(picked?.seal?.stored_file_id),
  };
  const dirty = title !== doc.title || body !== doc.body;
  const path = `bid-documents/${encodeURIComponent(doc.id)}`;

  async function send(label: string, fn: () => Promise<BidDocument>) {
    setBusy(label);
    setError(null);
    try {
      const saved = await fn();
      setTitle(saved.title);
      setBody(saved.body);
      await onSaved(saved);
    } catch (e) {
      setError((e as ApiError).detail);
    } finally {
      setBusy(null);
    }
  }

  const save = (status?: "draft" | "final") => send(status ?? "save", () => apiSend<BidDocument>("PATCH", path, { title, body, ...(status ? { status } : {}) }));
  const refill = () => {
    if (dirty || doc.status === "final") {
      if (!window.confirm("Fill this document again from the profile? Your edits to its text will be replaced.")) return;
    }
    void send("refill", () => apiSend<BidDocument>("POST", `${path}/refill`));
  };
  const blanks = body.split(BLANK_MARK).length - 1;
  const fillWithAi = () => {
    if (dirty && !window.confirm("Save your edits first? The AI fills the saved text; unsaved edits would be lost.")) return;
    void send("ai", () => apiSend<BidDocument>("POST", `${path}/fill-blanks`));
  };
  const fills = dirty ? [] : doc.ai_fills ?? [];

  return (
    <div className="mt-6 rounded-xl border border-line bg-subtle/60 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-medium text-ink">Review: {doc.title}</h3>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>
      {fills.length > 0 && <AiFills fills={fills} />}
      {ai && blanks > 0 && doc.status !== "final" && doc.source !== "annexure" && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-[12.5px] text-ink-2">
          <Button size="sm" variant="secondary" onClick={fillWithAi} disabled={busy !== null}>
            {busy === "ai" ? "Reading the tender…" : `Fill ${blanks} blank${blanks === 1 ? "" : "s"} with AI`}
          </Button>
          <span>The AI fills only what the tender or your records state, and shows where each value came from.</span>
        </div>
      )}
      {doc.missing.length > 0 && doc.blanks > 0 && (
        <p className="mt-2 text-[12.5px] text-ink-2">
          Not in the profile, left blank: {doc.missing.join(", ")}.{" "}
          <Link href="/company" className="underline underline-offset-2 hover:text-ink">
            Add them to the profile
          </Link>{" "}
          and use “Fill again”, or type them here.
        </p>
      )}
      <label htmlFor={`${id}-title`} className="mt-4 block text-[12.5px] font-medium text-ink-2">
        Title
      </label>
      <Input id={`${id}-title`} className="mt-1 w-full" value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
      <div className="mt-4">
        <Tabs
          label="How to show the document"
          value={view}
          onChange={setView}
          items={[
            { value: "document", label: "Document" },
            { value: "edit", label: "Edit text" },
            { value: "pdf", label: "PDF" },
          ]}
        />
      </div>
      <div className="mt-3">
        {view === "document" && (
          <>
            <DocumentPreview body={body} title={title} images={images} aiValues={dirty ? [] : (doc.ai_fills ?? []).map((f) => f.value)} />
            <p className="mt-1.5 text-[12px] text-ink-3">
              The signatory&rsquo;s name and date are added in the PDF. Signatures and the seal are kept on the{" "}
              <Link href="/company" className="underline underline-offset-2 hover:text-ink">
                Company page
              </Link>
              . Highlighted blanks are still to fill: use{" "}
              <button type="button" className="underline underline-offset-2 hover:text-ink" onClick={() => setView("edit")}>
                Edit text
              </button>
              .
            </p>
          </>
        )}
        {view === "edit" && (
          <>
            <label htmlFor={`${id}-body`} className="sr-only">
              Text
            </label>
            <Textarea
              id={`${id}-body`}
              className={cx("w-full font-mono text-[12.5px] leading-relaxed")}
              rows={18}
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
            <p className="mt-1.5 text-[12px] text-ink-3">
              “# ” starts a heading; a blank line starts a new paragraph; “| a | b |” lines make a table; [[signature]] is where the signatory signs. Blanks (______) are for you to fill. “Document” shows the result as you type.
            </p>
          </>
        )}
        {view === "pdf" && <PdfView path={`${path}/file?format=pdf`} stale={dirty} version={`${doc.title}|${doc.body}`} />}
      </div>
      {error && (
        <p role="alert" className="mt-3 text-[13px] text-bad">
          {error}
        </p>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button onClick={() => save()} disabled={busy !== null || !dirty}>
          {busy === "save" ? "Saving…" : "Save"}
        </Button>
        {doc.status === "final" ? (
          <Button variant="secondary" onClick={() => save("draft")} disabled={busy !== null}>
            Back to draft
          </Button>
        ) : (
          <Button variant="secondary" onClick={() => save("final")} disabled={busy !== null}>
            {busy === "final" ? "Saving…" : "Mark final"}
          </Button>
        )}
        {(doc.template_key || doc.extracted_item_id) && (
          <Button variant="ghost" onClick={refill} disabled={busy !== null}>
            {busy === "refill" ? "Filling…" : "Fill again"}
          </Button>
        )}
      </div>
    </div>
  );
}

/** The exact PDF the backend makes for the saved document (letterhead, signatory, signature and seal included). */
const BLANK_MARK = "______________________";

/** What the AI wrote into the blanks, each with the sentence it sits in and where the value came from. */
function AiFills({ fills }: { fills: AiFill[] }) {
  return (
    <div className="mt-3 rounded-lg border border-[#c7d7f5] bg-[#f3f7fe] p-3.5">
      <p className="text-[13px] font-medium text-ink">
        The AI filled {fills.length} blank{fills.length === 1 ? "" : "s"}. Check each value before you mark the document final.
      </p>
      <p className="mt-0.5 text-[12px] text-ink-2">They are marked in blue in the document. To change one, use Edit text.</p>
      <ul className="mt-2.5 space-y-2">
        {fills.map((f, i) => (
          <li key={i} className="rounded-md bg-white px-3 py-2 text-[12.5px] shadow-[inset_0_0_0_1px_#dbe5f7]">
            <p className="text-ink-2">
              {f.context.split("____").map((part, j, all) => (
                <span key={j}>
                  {part}
                  {j < all.length - 1 && <mark className="doc-ai">{f.value}</mark>}
                </span>
              ))}
            </p>
            <p className="mt-1 text-[12px] text-ink-3">
              {f.source.kind === "tender" ? (
                <>
                  From {f.source.file_name}, page {f.source.page}: <q className="text-ink-2">{f.source.quote}</q>
                </>
              ) : (
                <>From your records: {f.source.label ?? f.source.ref}</>
              )}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function PdfView({ path, stale, version }: { path: string; stale: boolean; version: string }) {
  const key = `${path}|${version}`;
  const [shown, setShown] = useState<{ key: string; url?: string; error?: string } | null>(null);

  useEffect(() => {
    let live = true;
    let made: string | null = null;
    apiBlob(path).then(
      (blob) => {
        if (!live) return;
        try {
          made = URL.createObjectURL(new Blob([blob], { type: "application/pdf" }));
          setShown({ key, url: made });
        } catch {
          setShown({ key, error: "This browser can't show the PDF here. Use Download PDF." });
        }
      },
      (e: ApiError) => live && setShown({ key, error: e.detail }),
    );
    return () => {
      live = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [path, key]);

  const current = shown?.key === key ? shown : null;
  const url = current?.url ?? null;
  const error = current?.error ?? null;

  return (
    <div>
      {stale && <p className="mb-2 text-[12.5px] text-ink-2">This is the saved version. Save to see your latest edits in the PDF.</p>}
      {error ? (
        <ErrorPanel message={error} />
      ) : url ? (
        <iframe title="PDF of the document" src={url} className="h-[75vh] min-h-[480px] w-full rounded-lg border border-line bg-white" />
      ) : (
        <LinesSkeleton label="Making the PDF" lines={6} />
      )}
    </div>
  );
}
