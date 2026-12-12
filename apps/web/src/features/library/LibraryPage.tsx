"use client";

import { type FormEvent, useId, useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { Badge, Button, Card, EmptyState, ErrorPanel, Field, Input, SectionTitle, Select, TableShell, Textarea, cx, fileInputClass, smallLabelClass, tableClass, TableSkeleton } from "@/components/ui";
import { type ApiError, apiGet, apiSend, apiUpload, fetcher } from "@/lib/api";
import { startDownload } from "@/lib/download";
import { DASH, formatBytes, formatDate, formatIst } from "@/lib/format";
import type { LibraryDocument, SignedUrl } from "@/lib/types";
import { fieldLabel } from "@/features/company/fieldLabels";
import { STORAGE_KEY, StorageMeter } from "./StorageMeter";

const LIBRARY_ACCEPT = ".pdf,.xls,.xlsx,.doc,.docx,.jpg,.jpeg,.png,.csv,.txt";
const NEW_TYPE = "__new__";
const AUTO_TYPE = "auto";
const READING = new Set(["queued", "reading"]);

type Values = { doc_type: string; title: string; year: string; valid_from: string; valid_until: string; notes: string };

const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

export function LibraryPage() {
  const [filter, setFilter] = useState("");
  const key = filter ? `library?doc_type=${encodeURIComponent(filter)}` : "library";
  // While a document is being read, check back every few seconds so its details appear without a reload.
  const { data, error, mutate } = useSWR<LibraryDocument[], ApiError>(key, fetcher, {
    refreshInterval: (latest) => (latest?.some((d) => d.read_status && READING.has(d.read_status)) ? 4000 : 0),
  });
  const { data: types } = useSWR<string[], ApiError>("library/types", fetcher);
  const { mutate: mutateAll } = useSWRConfig();
  const [editing, setEditing] = useState<LibraryDocument | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const filterId = useId();

  // Every library list (filtered or not), the type list and the storage meter.
  const refresh = () => mutateAll((k) => typeof k === "string" && (k.startsWith("library") || k === STORAGE_KEY));

  async function add(values: Values, file: File) {
    const form = new FormData();
    form.append("file", file, file.name);
    for (const [name, value] of Object.entries(values)) form.append(name, value.trim());
    const doc = await apiUpload<LibraryDocument>("library", form);
    setNotice(`Added ${doc.title}. It is being read now: company details it contains go into the company profile.`);
    await refresh();
  }

  async function save(doc: LibraryDocument, values: Values) {
    await apiSend<LibraryDocument>("PATCH", `library/${encodeURIComponent(doc.id)}`, {
      doc_type: values.doc_type.trim(),
      title: values.title.trim(),
      year: orNull(values.year),
      valid_from: orNull(values.valid_from),
      valid_until: orNull(values.valid_until),
      notes: orNull(values.notes),
    });
    setEditing(null);
    await refresh();
  }

  async function download(doc: LibraryDocument) {
    setActionError(null);
    try {
      const { url } = await apiGet<SignedUrl>(`files/${encodeURIComponent(doc.stored_file_id)}/url`);
      startDownload(url);
    } catch (e) {
      setActionError((e as ApiError).detail);
    }
  }

  async function readAgain(doc: LibraryDocument) {
    setActionError(null);
    try {
      await apiSend<LibraryDocument>("POST", `library/${encodeURIComponent(doc.id)}/read`);
      await refresh();
    } catch (e) {
      setActionError((e as ApiError).detail);
    }
  }

  async function remove(doc: LibraryDocument) {
    if (!window.confirm(`Remove ${doc.title} from the library? The file is kept on record.`)) return;
    setActionError(null);
    try {
      await apiSend("DELETE", `library/${encodeURIComponent(doc.id)}`);
      if (editing?.id === doc.id) setEditing(null);
      await refresh();
    } catch (e) {
      setActionError((e as ApiError).detail);
    }
  }

  const typeList = types ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-5">
        <label htmlFor={filterId} className="block">
          <span className={smallLabelClass}>Filter by type</span>
          <Select id={filterId} className="min-w-52" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All types</option>
            {typeList.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </Select>
        </label>
        <StorageMeter />
      </div>

      {actionError && <ErrorPanel message={actionError} />}
      {error ? (
        <ErrorPanel message={error.detail} onRetry={() => mutate()} />
      ) : !data ? (
        <TableShell>
          <TableSkeleton label="Loading documents" rows={5} cols={4} />
        </TableShell>
      ) : data.length === 0 ? (
        <Card>
          <EmptyState>{filter ? "No documents of this type." : "No documents yet."}</EmptyState>
        </Card>
      ) : (
        <TableShell>
          <table className={tableClass.table}>
            <caption className="sr-only">Company documents</caption>
            <thead className={tableClass.thead}>
              <tr>
                <th className={tableClass.th}>Type</th>
                <th className={tableClass.th}>Title</th>
                <th className={tableClass.th}>Year</th>
                <th className={tableClass.th}>Valid until</th>
                <th className={tableClass.th}>Size</th>
                <th className={cx(tableClass.th, "hidden xl:table-cell")}>Added</th>
                <th className={tableClass.th}>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className={tableClass.tbody}>
              {data.map((d) => (
                <tr key={d.id} className={cx(tableClass.tr, "align-top")}>
                  <td className={cx(tableClass.td, "whitespace-nowrap text-ink-2")}>{d.doc_type}</td>
                  <td className={cx(tableClass.td, "min-w-[14rem]")}>
                    <div className="font-medium tracking-[-0.01em] text-ink">{d.title}</div>
                    {d.notes && <div className="mt-1 text-[12.5px] text-ink-2">{d.notes}</div>}
                    <ReadingState doc={d} />
                  </td>
                  <td className={cx(tableClass.td, "whitespace-nowrap text-ink-2")}>{d.year ?? DASH}</td>
                  <td className={tableClass.td}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="whitespace-nowrap text-ink-2">{formatDate(d.valid_until)}</span>
                      {d.expired && <Badge tone="red">Expired</Badge>}
                      {d.expires_soon && <Badge tone="amber">Expires soon</Badge>}
                    </div>
                  </td>
                  <td className={cx(tableClass.td, "whitespace-nowrap tabular-nums text-ink-2")}>{formatBytes(d.size)}</td>
                  <td className={cx(tableClass.td, "hidden whitespace-nowrap text-ink-2 xl:table-cell")}>{formatIst(d.created_at)}</td>
                  <td className={cx(tableClass.td, "py-2.5")}>
                    <div className="flex justify-end gap-1.5">
                      <Button variant="secondary" size="sm" aria-label={`Download ${d.title}`} onClick={() => download(d)}>
                        Download
                      </Button>
                      {!(d.read_status && READING.has(d.read_status)) && (
                        <Button variant="ghost" size="sm" aria-label={`Read ${d.title} again`} onClick={() => readAgain(d)}>
                          Read again
                        </Button>
                      )}
                      <Button variant="ghost" size="sm" aria-label={`Edit ${d.title}`} onClick={() => setEditing(d)}>
                        Edit
                      </Button>
                      <Button variant="ghost" size="sm" className="hover:bg-red-50 hover:text-bad" aria-label={`Remove ${d.title}`} onClick={() => remove(d)}>
                        Remove
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableShell>
      )}

      {editing && (
        <Card className="sm:p-7">
          <SectionTitle title={`Edit ${editing.title}`} />
          <div className="mt-6">
            <DocumentForm
              key={editing.id}
              name={`Edit ${editing.title}`}
              types={typeList}
              initial={editing}
              submitLabel="Save changes"
              onSubmit={(values) => save(editing, values)}
              onCancel={() => setEditing(null)}
            />
          </div>
        </Card>
      )}

      <Card className="sm:p-7">
        <SectionTitle
          title="Add a document"
          description="Upload it once here and reuse it in every bid. The app reads it and fills the company profile: GST, PAN, CIN, Udyam, bank details, turnover. Add your letterhead, signature and seal as images to have them printed on drafted forms."
        />
        {notice && <p className="mt-4 text-[13px] text-ok">{notice}</p>}
        <div className="mt-6">
          <DocumentForm
            name="Add a document"
            types={typeList}
            withFile
            submitLabel="Add document"
            onSubmit={(values, file) => add(values, file!)}
            onStart={() => setNotice(null)}
          />
        </div>
      </Card>
    </div>
  );
}

function DocumentForm(props: {
  name: string;
  types: string[];
  initial?: LibraryDocument;
  withFile?: boolean;
  submitLabel: string;
  onSubmit: (values: Values, file?: File) => Promise<void>;
  onCancel?: () => void;
  onStart?: () => void;
}) {
  const { initial } = props;
  const id = useId();
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState(initial?.doc_type ?? (props.withFile ? AUTO_TYPE : ""));
  const [newType, setNewType] = useState("");
  const [title, setTitle] = useState(initial?.title ?? "");
  const [year, setYear] = useState(initial?.year ?? "");
  const [validFrom, setValidFrom] = useState(initial?.valid_from ?? "");
  const [validUntil, setValidUntil] = useState(initial?.valid_until ?? "");
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [formKey, setFormKey] = useState(0); // remounts the file input after a successful add

  // Keep a type the list doesn't know yet (e.g. while editing) selectable.
  const options = docType && docType !== NEW_TYPE && !props.types.includes(docType) ? [docType, ...props.types] : props.types;

  async function submit(e: FormEvent) {
    e.preventDefault();
    props.onStart?.();
    setError(null);
    const type = docType === NEW_TYPE ? newType.trim() : docType;
    if (props.withFile && !file) return setError("Choose a file to add.");
    if (!type) return setError(docType === NEW_TYPE ? "Enter the new type's name." : "Choose a document type.");
    if (validFrom && validUntil && validUntil < validFrom) return setError("Valid until cannot be before valid from.");
    setBusy(true);
    try {
      await props.onSubmit(
        { doc_type: type, title, year, valid_from: validFrom, valid_until: validUntil, notes },
        file ?? undefined,
      );
      if (props.withFile) {
        setFile(null);
        setDocType(AUTO_TYPE);
        setNewType("");
        setTitle("");
        setYear("");
        setValidFrom("");
        setValidUntil("");
        setNotes("");
        setFormKey((k) => k + 1);
      }
    } catch (err) {
      setError((err as ApiError).detail);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form aria-label={props.name} onSubmit={submit} noValidate className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
      {props.withFile && (
        <Field label="File" htmlFor={`${id}-file`} hint="One document at a time, up to 25 MB.">
          <input
            key={formKey}
            id={`${id}-file`}
            type="file"
            accept={LIBRARY_ACCEPT}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className={fileInputClass}
          />
        </Field>
      )}
      <Field label="Document type" htmlFor={`${id}-type`}>
        <Select id={`${id}-type`} value={docType} onChange={(e) => setDocType(e.target.value)} className="w-full">
          {props.withFile ? <option value={AUTO_TYPE}>Detect automatically</option> : <option value="">Choose a type</option>}
          {options.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
          <option value={NEW_TYPE}>New type…</option>
        </Select>
      </Field>
      {docType === NEW_TYPE && (
        <Field label="New type name" htmlFor={`${id}-newtype`}>
          <Input id={`${id}-newtype`} value={newType} maxLength={100} onChange={(e) => setNewType(e.target.value)} />
        </Field>
      )}
      <Field label="Title" htmlFor={`${id}-title`} hint={props.withFile ? "Leave empty to use the file name." : undefined}>
        <Input id={`${id}-title`} value={title} onChange={(e) => setTitle(e.target.value)} />
      </Field>
      <Field label="Year" htmlFor={`${id}-year`} hint="For yearly documents, e.g. 2025-26.">
        <Input id={`${id}-year`} value={year} maxLength={20} onChange={(e) => setYear(e.target.value)} />
      </Field>
      <Field label="Valid from" htmlFor={`${id}-from`}>
        <Input id={`${id}-from`} type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)} />
      </Field>
      <Field label="Valid until" htmlFor={`${id}-until`}>
        <Input id={`${id}-until`} type="date" value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
      </Field>
      <div className="sm:col-span-full">
        <Field label="Notes" htmlFor={`${id}-notes`}>
          <Textarea id={`${id}-notes`} value={notes} rows={2} onChange={(e) => setNotes(e.target.value)} />
        </Field>
      </div>
      {error && (
        <p role="alert" className="text-[13px] text-red-700 sm:col-span-full">
          {error}
        </p>
      )}
      <div className="flex gap-2 border-t border-line-soft pt-5 sm:col-span-full">
        <Button type="submit" disabled={busy}>
          {busy ? "Saving…" : props.submitLabel}
        </Button>
        {props.onCancel && (
          <Button variant="secondary" onClick={props.onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

function ReadingState({ doc }: { doc: LibraryDocument }) {
  const [open, setOpen] = useState(false);
  if (!doc.read_status) return null;
  if (READING.has(doc.read_status)) {
    return (
      <div className="mt-1.5 flex items-center gap-2 text-[12.5px] text-ink-2">
        <Badge tone="amber">Reading</Badge>
        <span>Looking for company details…</span>
      </div>
    );
  }
  const facts = doc.facts.filter((f) => f.key !== "doc_type");
  return (
    <div className="mt-1.5 text-[12.5px] text-ink-2">
      {doc.read_status === "failed" || doc.read_status === "unsupported" ? (
        <Badge tone="red">Not read</Badge>
      ) : null}{" "}
      {doc.read_message}
      {facts.length > 0 && (
        <>
          {" "}
          <button type="button" className="underline underline-offset-2 hover:text-ink" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? "Hide details found" : `${facts.length} detail${facts.length === 1 ? "" : "s"} found`}
          </button>
          {open && (
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 rounded-md border border-line-soft bg-subtle p-2.5">
              {facts.map((f) => (
                <div key={f.key} className="contents">
                  <dt className="whitespace-nowrap text-ink-3">{fieldLabel(f.key)}</dt>
                  <dd className="break-words text-ink">
                    {f.value} <span className="text-ink-3">(page {f.page}{f.source === "ai" ? ", AI" : ""})</span>
                  </dd>
                </div>
              ))}
            </dl>
          )}
        </>
      )}
    </div>
  );
}
