"use client";

import { type FormEvent, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, Input, SectionTitle } from "@/components/ui";
import type { Director, ExperienceEntry, ListSuggestion } from "@/features/annexures/types";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import type { CompanyProfile } from "@/lib/types";

const PROFILE_KEY = "company/profile";
const SUGGESTIONS_KEY = "company/list-suggestions";

type Profile = CompanyProfile & { directors?: Director[]; experience?: ExperienceEntry[] };

// The fields PUT /company/profile accepts (it refuses others, such as id and filled_from).
const BODY_KEYS = [
  "legal_name", "registered_address", "pan", "gstin", "cin", "udyam", "year_of_incorporation", "signatory_name", "signatory_designation",
  "phone", "email", "bank_account_name", "bank_account_number", "bank_ifsc", "bank_name_branch", "turnover", "extras",
] as const;

/** The whole profile as PUT takes it, with one list changed: PUT replaces every field it is given. */
export function profileBody(p: Profile, change: { directors?: Director[]; experience?: ExperienceEntry[] }) {
  const body: Record<string, unknown> = {};
  for (const k of BODY_KEYS) body[k] = p[k];
  // Net worth only when the backend sent it: older ones refuse the field, newer ones would clear it if left out.
  if (p.net_worth !== undefined) body.net_worth = p.net_worth;
  return { ...body, ...change };
}

const amount = (v: string | null | undefined) => (v ? Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 }) : "");
const blank = (v: string) => (v.trim() ? v.trim() : null);

/** Directors (who can sign) and past works (for experience tables): typed in, or accepted from the documents read. */
export function DirectorsExperience() {
  const { data: profile, mutate } = useSWR<Profile, ApiError>(PROFILE_KEY, fetcher);
  const { data: suggestions, mutate: mutateSuggestions } = useSWR<ListSuggestion[], ApiError>(SUGGESTIONS_KEY, fetcher);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState<"director" | "work" | null>(null);
  const [editingWork, setEditingWork] = useState<string | null>(null);

  if (!profile) return null;
  const directors = profile.directors ?? [];
  const experience = profile.experience ?? [];

  async function run(label: string, fn: () => Promise<Profile | void>) {
    setBusy(label);
    setError(null);
    try {
      const next = await fn();
      if (next) await mutate(next, { revalidate: false });
      return true;
    } catch (e) {
      setError((e as ApiError).detail);
      return false;
    } finally {
      setBusy(null);
    }
  }
  const save = (change: { directors?: Director[]; experience?: ExperienceEntry[] }, label: string) =>
    run(label, () => apiSend<Profile>("PUT", PROFILE_KEY, profileBody(profile, change)));
  const accept = (s: ListSuggestion) =>
    run(`accept:${s.id}`, async () => {
      const next = await apiSend<Profile>("POST", `${SUGGESTIONS_KEY}/${encodeURIComponent(s.id)}/accept`);
      await mutateSuggestions();
      return next;
    });
  const dismiss = (s: ListSuggestion) =>
    run(`dismiss:${s.id}`, async () => {
      await apiSend("POST", `${SUGGESTIONS_KEY}/${encodeURIComponent(s.id)}/dismiss`);
      await mutateSuggestions();
    });

  return (
    <Card className="sm:p-7">
      <SectionTitle
        title="Directors and past works"
        description="Annexures ask who the directors are, who signs, and which similar works the company has done. Add them once here; every annexure is filled from them."
      />
      {error && (
        <p role="alert" className="mt-3 text-[13px] text-bad">
          {error}
        </p>
      )}

      {suggestions && suggestions.length > 0 && (
        <div className="mt-5 rounded-lg border border-accent/15 bg-accent-soft/40 p-4">
          <h3 className="text-[13px] font-medium text-ink">Found in your documents ({suggestions.length})</h3>
          <ul className="mt-2 space-y-2">
            {suggestions.map((s) => {
              const name = String(s.kind === "director" ? s.data.name ?? "" : s.data.client ?? "");
              const detail = s.kind === "director" ? [s.data.designation, s.data.din && `DIN ${s.data.din}`] : [s.data.work, s.data.order_value_inr && `Rs ${amount(String(s.data.order_value_inr))}`];
              const from = s.sources[0];
              return (
                <li key={s.id} className="flex flex-wrap items-start justify-between gap-2 text-[13px]">
                  <span>
                    <Badge tone="grey">{s.kind === "director" ? "Director" : "Past work"}</Badge> <span className="text-ink">{name}</span>
                    <span className="text-ink-2">{detail.filter(Boolean).map((d) => ` · ${d}`).join("")}</span>
                    {from?.title && <span className="text-ink-3">{` · from ${from.title}${from.page ? `, page ${from.page}` : ""}`}</span>}
                  </span>
                  <span className="flex gap-1.5">
                    <Button size="sm" disabled={busy !== null} onClick={() => accept(s)} aria-label={`Add ${s.kind === "director" ? "director" : "past work"} ${name}`}>
                      Add
                    </Button>
                    <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => dismiss(s)} aria-label={`Dismiss ${name}`}>
                      Dismiss
                    </Button>
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      <div className="mt-6 grid gap-8 lg:grid-cols-2">
        <section aria-labelledby="directors-title">
          <div className="flex items-center justify-between gap-2">
            <h3 id="directors-title" className="text-[13px] font-medium text-ink">Directors</h3>
            <Button size="sm" variant="ghost" onClick={() => setAdding("director")} disabled={adding !== null}>
              Add director
            </Button>
          </div>
          {directors.length === 0 && adding !== "director" && <p className="mt-2 text-[12.5px] text-ink-2">No directors added yet.</p>}
          <ul className="mt-2 divide-y divide-line-soft">
            {directors.map((d, i) => (
              <li key={`${d.name}-${i}`} className="flex items-start justify-between gap-2 py-2 text-[13px]">
                <span>
                  <span className="text-ink">{d.name}</span>
                  <span className="text-ink-2">{[d.designation, d.din && `DIN ${d.din}`].filter(Boolean).map((x) => ` · ${x}`).join("")}</span>
                </span>
                <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => save({ directors: directors.filter((_, j) => j !== i) }, `rm-d:${i}`)} aria-label={`Remove director ${d.name}`}>
                  Remove
                </Button>
              </li>
            ))}
          </ul>
          {adding === "director" && (
            <DirectorForm busy={busy !== null} onCancel={() => setAdding(null)} onSave={async (d) => (await save({ directors: [...directors, d] }, "add-d")) && setAdding(null)} />
          )}
        </section>

        <section aria-labelledby="works-title">
          <div className="flex items-center justify-between gap-2">
            <h3 id="works-title" className="text-[13px] font-medium text-ink">Past works</h3>
            <Button size="sm" variant="ghost" onClick={() => setAdding("work")} disabled={adding !== null}>
              Add past work
            </Button>
          </div>
          {experience.length === 0 && adding !== "work" && <p className="mt-2 text-[12.5px] text-ink-2">No past works added yet. Upload work orders and completion certificates to Company documents and they are offered here.</p>}
          <ul className="mt-2 divide-y divide-line-soft">
            {experience.map((w) => (
              <li key={w.id} className="flex items-start justify-between gap-2 py-2 text-[13px]">
                <span className="min-w-0">
                  <span className="text-ink">{w.client}</span>
                  <span className="text-ink-2"> · {w.work}</span>
                  <span className="block text-[12px] text-ink-3">
                    {w.order_value_inr ? <span>{amount(w.order_value_inr)}</span> : <span className="text-[#8a5600]">No value</span>}
                    {" · "}
                    {w.completion_date ? `completed ${w.completion_date}` : <span className="text-[#8a5600]">no completion date</span>}
                  </span>
                </span>
                <span className="flex shrink-0 gap-1">
                  <Button size="sm" variant="ghost" disabled={busy !== null || adding !== null} onClick={() => setEditingWork(w.id)} aria-label={`Edit past work ${w.client}`}>
                    Edit
                  </Button>
                  <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => save({ experience: experience.filter((x) => x.id !== w.id) }, `rm-w:${w.id}`)} aria-label={`Remove past work ${w.client}`}>
                    Remove
                  </Button>
                </span>
              </li>
            ))}
            {editingWork && (
              <li>
                <WorkForm
                  initial={experience.find((x) => x.id === editingWork)}
                  busy={busy !== null}
                  onCancel={() => setEditingWork(null)}
                  onSave={async (w) => (await save({ experience: experience.map((x) => (x.id === w.id ? w : x)) }, "edit-w")) && setEditingWork(null)}
                />
              </li>
            )}
          </ul>
          {adding === "work" && (
            <WorkForm busy={busy !== null} onCancel={() => setAdding(null)} onSave={async (w) => (await save({ experience: [...experience, w] }, "add-w")) && setAdding(null)} />
          )}
        </section>
      </div>
    </Card>
  );
}

function TextInput({ id, label, value, onChange, type = "text" }: { id: string; label: string; value: string; onChange: (v: string) => void; type?: string }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-[12px] text-ink-2">
        {label}
      </label>
      <Input id={id} type={type} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}

function DirectorForm({ busy, onSave, onCancel }: { busy: boolean; onSave: (d: Director) => void; onCancel: () => void }) {
  const [v, setV] = useState({ name: "", designation: "", din: "", pan: "", address: "", share: "" });
  const set = (k: keyof typeof v) => (x: string) => setV((s) => ({ ...s, [k]: x }));
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!v.name.trim()) return;
    onSave({ name: v.name.trim(), designation: blank(v.designation), din: blank(v.din), pan: blank(v.pan.toUpperCase()), address: blank(v.address), share_percent: blank(v.share) });
  }
  return (
    <form onSubmit={submit} className="mt-3 grid gap-2 rounded-lg border border-line p-3 sm:grid-cols-2">
      <TextInput id="d-name" label="Director's name" value={v.name} onChange={set("name")} />
      <TextInput id="d-designation" label="Designation" value={v.designation} onChange={set("designation")} />
      <TextInput id="d-din" label="DIN" value={v.din} onChange={set("din")} />
      <TextInput id="d-pan" label="PAN" value={v.pan} onChange={set("pan")} />
      <TextInput id="d-address" label="Address" value={v.address} onChange={set("address")} />
      <TextInput id="d-share" label="Shareholding %" value={v.share} onChange={set("share")} />
      <div className="flex gap-2 sm:col-span-2">
        <Button size="sm" type="submit" disabled={busy || !v.name.trim()}>
          Save director
        </Button>
        <Button size="sm" variant="ghost" type="button" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function WorkForm({ initial, busy, onSave, onCancel }: { initial?: ExperienceEntry; busy: boolean; onSave: (w: ExperienceEntry) => void; onCancel: () => void }) {
  const [v, setV] = useState({
    client: initial?.client ?? "", work: initial?.work ?? "", order_no: initial?.order_no ?? "", order_date: initial?.order_date ?? "",
    completion_date: initial?.completion_date ?? "", value: initial?.order_value_inr ?? "", completed: initial?.completed_value_inr ?? "",
  });
  const set = (k: keyof typeof v) => (x: string) => setV((s) => ({ ...s, [k]: x }));
  function submit(e: FormEvent) {
    e.preventDefault();
    if (!v.client.trim() || !v.work.trim()) return;
    onSave({
      // Editing keeps the id (annexures that chose this work still find it) and the documents it came from.
      ...(initial ?? {}), id: initial?.id ?? crypto.randomUUID().replaceAll("-", ""), client: v.client.trim(), work: v.work.trim(), order_no: blank(v.order_no),
      order_date: blank(v.order_date), completion_date: blank(v.completion_date), order_value_inr: blank(v.value),
      completed_value_inr: blank(v.completed), status: v.completion_date ? "completed" : null,
    });
  }
  return (
    <form onSubmit={submit} className="mt-3 grid gap-2 rounded-lg border border-line p-3 sm:grid-cols-2">
      <TextInput id="w-client" label="Client" value={v.client} onChange={set("client")} />
      <TextInput id="w-work" label="Name of work" value={v.work} onChange={set("work")} />
      <TextInput id="w-order" label="Order number" value={v.order_no} onChange={set("order_no")} />
      <TextInput id="w-order-date" label="Order date" type="date" value={v.order_date} onChange={set("order_date")} />
      <TextInput id="w-done" label="Completion date" type="date" value={v.completion_date} onChange={set("completion_date")} />
      <TextInput id="w-value" label="Order value (Rs)" value={v.value} onChange={set("value")} />
      <TextInput id="w-completed" label="Completed value (Rs)" value={v.completed} onChange={set("completed")} />
      <div className="flex gap-2 sm:col-span-2">
        <Button size="sm" type="submit" disabled={busy || !v.client.trim() || !v.work.trim()}>
          Save past work
        </Button>
        <Button size="sm" variant="ghost" type="button" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
