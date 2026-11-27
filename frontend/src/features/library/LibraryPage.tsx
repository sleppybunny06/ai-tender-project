"use client";

import { type FormEvent, useId, useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { Badge, Button, Card, ErrorPanel, Field, Input, Select } from "@/components/ui";
import { type ApiError, apiGet, apiSend, apiUpload, fetcher } from "@/lib/api";
import { startDownload } from "@/lib/download";
import { DASH, formatBytes, formatDate, formatIst } from "@/lib/format";
import type { LibraryDocument, SignedUrl } from "@/lib/types";
import { STORAGE_KEY, StorageMeter } from "./StorageMeter";

const LIBRARY_ACCEPT = ".pdf,.xls,.xlsx,.doc,.docx,.jpg,.jpeg,.png,.csv,.txt";
const NEW_TYPE = "__new__";

type Values = { doc_type: string; title: string; year: string; valid_from: string; valid_until: string; notes: string };

const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

export function LibraryPage() {
  const [filter, setFilter] = useState("");
  const key = filter ? `library?doc_type=${encodeURIComponent(filter)}` : "library";
  const { data, error, mutate } = useSWR<LibraryDocument[], ApiError>(key, fetcher);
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
    setNotice(`Added ${doc.title}.`);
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
    <div className="space-y-4">
      <StorageMeter />

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold text-slate-900">Documents</h2>
          <label htmlFor={filterId} className="flex items-center gap-2 text-sm text-slate-600">
            Filter by type
            <Select id={filterId} value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">All types</option>
              {typeList.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
          </label>
        </div>
        {actionError && <ErrorPanel message={actionError} />}
        {error ? (
          <ErrorPanel message={error.detail} onRetry={() => mutate()} />
        ) : !data ? (
          <p className="text-sm text-slate-500">Loading documents…</p>
        ) : data.length === 0 ? (
          <p className="text-sm text-slate-500">{filter ? "No documents of this type." : "No documents yet."}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <caption className="sr-only">Company documents</caption>
              <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="py-2 pr-3 font-medium">Type</th>
                  <th className="py-2 pr-3 font-medium">Title</th>
                  <th className="py-2 pr-3 font-medium">Year</th>
                  <th className="py-2 pr-3 font-medium">Valid until</th>
                  <th className="py-2 pr-3 font-medium">Size</th>
                  <th className="py-2 pr-3 font-medium">Added</th>
                  <th className="py-2 font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.map((d) => (
                  <tr key={d.id} className="align-top">
                    <td className="py-2 pr-3 text-slate-700">{d.doc_type}</td>
                    <td className="py-2 pr-3">
                      <div className="font-medium text-slate-900">{d.title}</div>
                      {d.notes && <div className="text-xs text-slate-500">{d.notes}</div>}
                    </td>
                    <td className="py-2 pr-3 text-slate-700">{d.year ?? DASH}</td>
                    <td className="py-2 pr-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-slate-700">{formatDate(d.valid_until)}</span>
                        {d.expired && <Badge tone="red">Expired</Badge>}
                        {d.expires_soon && <Badge tone="amber">Expires soon</Badge>}
                      </div>
                    </td>
                    <td className="py-2 pr-3 whitespace-nowrap text-slate-700">{formatBytes(d.size)}</td>
                    <td className="py-2 pr-3 whitespace-nowrap text-slate-700">{formatIst(d.created_at)}</td>
                    <td className="py-2">
                      <div className="flex flex-wrap justify-end gap-2">
                        <Button variant="secondary" aria-label={`Download ${d.title}`} onClick={() => download(d)}>
                          Download
                        </Button>
                        <Button variant="secondary" aria-label={`Edit ${d.title}`} onClick={() => setEditing(d)}>
                          Edit
                        </Button>
                        <Button variant="danger" aria-label={`Remove ${d.title}`} onClick={() => remove(d)}>
                          Remove
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {editing && (
        <Card>
          <DocumentForm
            key={editing.id}
            name={`Edit ${editing.title}`}
            types={typeList}
            initial={editing}
            submitLabel="Save changes"
            onSubmit={(values) => save(editing, values)}
            onCancel={() => setEditing(null)}
          />
        </Card>
      )}

      <Card>
        <h2 className="mb-3 text-sm font-semibold text-slate-900">Add a document</h2>
        {notice && <p className="mb-3 text-sm text-green-700">{notice}</p>}
        <DocumentForm
          name="Add a document"
          types={typeList}
          withFile
          submitLabel="Add document"
          onSubmit={(values, file) => add(values, file!)}
          onStart={() => setNotice(null)}
        />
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
  const [docType, setDocType] = useState(initial?.doc_type ?? "");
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
        setDocType("");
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
    <form aria-label={props.name} onSubmit={submit} noValidate className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      {props.withFile && (
        <Field label="File" htmlFor={`${id}-file`} hint="One document at a time, up to 25 MB.">
          <input
            key={formKey}
            id={`${id}-file`}
            type="file"
            accept={LIBRARY_ACCEPT}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm text-slate-700 file:mr-3 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium"
          />
        </Field>
      )}
      <Field label="Document type" htmlFor={`${id}-type`}>
        <Select id={`${id}-type`} value={docType} onChange={(e) => setDocType(e.target.value)} className="w-full">
          <option value="">Choose a type</option>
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
      <div className="sm:col-span-2">
        <Field label="Notes" htmlFor={`${id}-notes`}>
          <textarea
            id={`${id}-notes`}
            value={notes}
            rows={2}
            onChange={(e) => setNotes(e.target.value)}
            className="w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm focus:border-blue-600 focus:outline-none"
          />
        </Field>
      </div>
      {error && (
        <p role="alert" className="text-sm text-red-700 sm:col-span-2">
          {error}
        </p>
      )}
      <div className="flex gap-2 sm:col-span-2">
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
