"use client";

import { type FormEvent, type ReactNode, useEffect, useId, useState } from "react";
import useSWR from "swr";
import { Button, Card, cx, ErrorPanel, Input } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import type { CompanyProfile } from "@/lib/types";

const MAX_TURNOVER = 10;
const PROFILE_KEY = "company/profile";

const TEXT_KEYS = [
  "legal_name",
  "registered_address",
  "pan",
  "gstin",
  "cin",
  "udyam",
  "signatory_name",
  "signatory_designation",
  "phone",
  "email",
  "bank_account_name",
  "bank_account_number",
  "bank_ifsc",
  "bank_name_branch",
] as const;
type TextKey = (typeof TEXT_KEYS)[number];
const UPPER: ReadonlySet<TextKey> = new Set(["pan", "gstin", "bank_ifsc"]);

type Row = { id: number; a: string; b: string };
type FormState = { text: Record<TextKey, string>; year: string; turnover: Row[]; extras: Row[] };

let nextRowId = 1;
const row = (a = "", b = ""): Row => ({ id: nextRowId++, a, b });

function toState(p: CompanyProfile): FormState {
  const text = Object.fromEntries(TEXT_KEYS.map((k) => [k, p[k] ?? ""])) as Record<TextKey, string>;
  return {
    text,
    year: p.year_of_incorporation === null ? "" : String(p.year_of_incorporation),
    turnover: p.turnover.map((t) => row(t.year, t.amount_inr)),
    extras: Object.entries(p.extras).map(([k, v]) => row(k, v)),
  };
}

/** The full PUT body. Blank text is sent as "" (the server stores it as empty). */
function toBody(s: FormState) {
  const extras: Record<string, string> = {};
  for (const r of s.extras) if (r.a.trim() || r.b.trim()) extras[r.a.trim()] = r.b;
  return {
    ...s.text,
    year_of_incorporation: s.year.trim() === "" ? null : Number(s.year),
    turnover: s.turnover.filter((r) => r.a.trim() || r.b.trim()).map((r) => ({ year: r.a.trim(), amount_inr: r.b.trim() })),
    extras,
  };
}

const same = (a: FormState, b: FormState) => JSON.stringify(toBody(a)) === JSON.stringify(toBody(b));

export function ProfileForm() {
  const { data, error, mutate } = useSWR<CompanyProfile, ApiError>(PROFILE_KEY, fetcher);
  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;
  if (!data) return <p className="text-sm text-slate-500">Loading the company profile…</p>;
  return <Editor key={data.id} initial={data} onSaved={(p) => mutate(p, { revalidate: false })} />;
}

function Editor({ initial, onSaved }: { initial: CompanyProfile; onSaved: (p: CompanyProfile) => void }) {
  const [state, setState] = useState(() => toState(initial));
  const [baseline, setBaseline] = useState(state);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const dirty = !same(state, baseline);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = ""; // older browsers need this to show the prompt
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  function update(fn: (s: FormState) => FormState) {
    setSaved(false);
    setState(fn);
  }
  const setText = (k: TextKey, v: string) => update((s) => ({ ...s, text: { ...s.text, [k]: UPPER.has(k) ? v.toUpperCase() : v } }));
  const setRows = (list: "turnover" | "extras", rows: Row[]) => update((s) => ({ ...s, [list]: rows }));

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErrors({});
    setFormError(null);
    setSaved(false);
    try {
      const updated = await apiSend<CompanyProfile>("PUT", PROFILE_KEY, toBody(state));
      const next = toState(updated);
      setState(next);
      setBaseline(next);
      setSaved(true);
      onSaved(updated);
    } catch (err) {
      const apiError = err as ApiError;
      if (apiError.status === 422 && Object.keys(apiError.fields).length > 0) {
        setErrors(apiError.fields);
        setFormError("Some fields need attention.");
      } else {
        setFormError(apiError.detail);
      }
    } finally {
      setBusy(false);
    }
  }

  const text = (k: TextKey, label: string, opts: { hint?: string; type?: string; multiline?: boolean; maxLength?: number } = {}) => (
    <TextField
      label={label}
      value={state.text[k]}
      onChange={(v) => setText(k, v)}
      error={errors[k]}
      hint={opts.hint}
      type={opts.type}
      multiline={opts.multiline}
      maxLength={opts.maxLength}
    />
  );

  return (
    <form onSubmit={save} noValidate className="space-y-4">
      <Section title="Company">
        {text("legal_name", "Legal name")}
        <TextField
          label="Year of incorporation"
          type="number"
          value={state.year}
          onChange={(v) => update((s) => ({ ...s, year: v }))}
          error={errors.year_of_incorporation}
        />
        <div className="sm:col-span-2">{text("registered_address", "Registered address", { multiline: true })}</div>
      </Section>

      <Section title="Identifiers">
        {text("pan", "PAN", { hint: "10 characters, e.g. ABCDE1234F", maxLength: 10 })}
        {text("gstin", "GSTIN", { hint: "15 characters", maxLength: 15 })}
        {text("cin", "CIN", { maxLength: 50 })}
        {text("udyam", "Udyam registration no.", { maxLength: 50 })}
      </Section>

      <Section title="Authorised signatory">
        {text("signatory_name", "Signatory name")}
        {text("signatory_designation", "Designation")}
      </Section>

      <Section title="Contact">
        {text("phone", "Phone", { maxLength: 50 })}
        {text("email", "Email", { type: "email" })}
      </Section>

      <Section title="Bank (for refunds)">
        {text("bank_account_name", "Account name")}
        {text("bank_account_number", "Account number", { maxLength: 50 })}
        {text("bank_ifsc", "IFSC", { hint: "11 characters, e.g. SBIN0001234", maxLength: 11 })}
        {text("bank_name_branch", "Bank and branch")}
      </Section>

      <RowsSection
        title="Turnover"
        help="Annual turnover by financial year, as on the CA certificate."
        rows={state.turnover}
        onChange={(rows) => setRows("turnover", rows)}
        heads={["Financial year", "Turnover (₹)"]}
        labels={(i) => [`Financial year ${i}`, `Turnover ${i} (₹)`, `Remove year ${i}`]}
        placeholders={["2024-25", "12500000"]}
        errorFor={(i, part) => errors[`turnover.${i}.${part === 0 ? "year" : "amount_inr"}`]}
        listError={errors.turnover}
        empty="No turnover added yet."
        addLabel="Add year"
        max={MAX_TURNOVER}
        maxNote={`At most ${MAX_TURNOVER} years.`}
      />

      <RowsSection
        title="Other details"
        help="Anything else annexures ask for: EPF code, ESI code, labour licence no. and so on."
        rows={state.extras}
        onChange={(rows) => setRows("extras", rows)}
        heads={["Detail", "Value"]}
        labels={(i) => [`Detail name ${i}`, `Detail value ${i}`, `Remove detail ${i}`]}
        placeholders={["EPF code", ""]}
        errorFor={() => undefined}
        listError={errors.extras}
        empty="No other details yet."
        addLabel="Add detail"
        max={50}
        maxNote="At most 50 details."
      />

      {formError && (
        <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          {formError}
        </p>
      )}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save profile"}
        </Button>
        {saved && <span className="text-sm text-green-700">Saved.</span>}
        {dirty && !busy && <span className="text-sm text-slate-500">Unsaved changes</span>}
      </div>
    </form>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card>
      <fieldset>
        <legend className="mb-3 text-sm font-semibold text-slate-900">{title}</legend>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{children}</div>
      </fieldset>
    </Card>
  );
}

function TextField(props: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  error?: string;
  hint?: string;
  type?: string;
  multiline?: boolean;
  maxLength?: number;
}) {
  const id = useId();
  const described = props.error ? `${id}-error` : props.hint ? `${id}-hint` : undefined;
  const common = {
    id,
    value: props.value,
    "aria-invalid": props.error ? true : undefined,
    "aria-describedby": described,
    maxLength: props.maxLength,
  };
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-sm font-medium text-slate-700">
        {props.label}
      </label>
      {props.multiline ? (
        <textarea
          {...common}
          rows={2}
          onChange={(e) => props.onChange(e.target.value)}
          className={cx(
            "w-full rounded-md border px-3 py-1.5 text-sm focus:border-blue-600 focus:outline-none",
            props.error ? "border-red-400" : "border-slate-300",
          )}
        />
      ) : (
        <Input {...common} type={props.type ?? "text"} onChange={(e) => props.onChange(e.target.value)} className={props.error ? "border-red-400" : undefined} />
      )}
      {props.error ? (
        <p id={`${id}-error`} className="text-xs text-red-700">
          {props.error}
        </p>
      ) : (
        props.hint && (
          <p id={`${id}-hint`} className="text-xs text-slate-500">
            {props.hint}
          </p>
        )
      )}
    </div>
  );
}

function RowsSection(props: {
  title: string;
  help: string;
  rows: Row[];
  onChange: (rows: Row[]) => void;
  heads: [string, string];
  labels: (n: number) => [string, string, string];
  placeholders: [string, string];
  errorFor: (index: number, part: 0 | 1) => string | undefined;
  listError?: string;
  empty: string;
  addLabel: string;
  max: number;
  maxNote: string;
}) {
  const id = useId();
  const full = props.rows.length >= props.max;
  const change = (i: number, part: "a" | "b", v: string) => props.onChange(props.rows.map((r, j) => (j === i ? { ...r, [part]: v } : r)));

  return (
    <Card>
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold text-slate-900">{props.title}</legend>
        <p className="text-xs text-slate-500">{props.help}</p>
        {props.rows.length === 0 ? (
          <p className="text-sm text-slate-500">{props.empty}</p>
        ) : (
          <table className="w-full max-w-2xl text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="pb-1 pr-2 font-medium">{props.heads[0]}</th>
                <th className="pb-1 pr-2 font-medium">{props.heads[1]}</th>
                <th className="pb-1">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {props.rows.map((r, i) => {
                const [labelA, labelB, removeLabel] = props.labels(i + 1);
                const errA = props.errorFor(i, 0);
                const errB = props.errorFor(i, 1);
                return (
                  <tr key={r.id} className="align-top">
                    <td className="py-1 pr-2">
                      <Input
                        aria-label={labelA}
                        value={r.a}
                        placeholder={props.placeholders[0]}
                        aria-invalid={errA ? true : undefined}
                        aria-describedby={errA ? `${id}-${r.id}-a` : undefined}
                        onChange={(e) => change(i, "a", e.target.value)}
                      />
                      {errA && (
                        <p id={`${id}-${r.id}-a`} className="mt-1 text-xs text-red-700">
                          {errA}
                        </p>
                      )}
                    </td>
                    <td className="py-1 pr-2">
                      <Input
                        aria-label={labelB}
                        value={r.b}
                        placeholder={props.placeholders[1]}
                        inputMode={props.title === "Turnover" ? "decimal" : undefined}
                        aria-invalid={errB ? true : undefined}
                        aria-describedby={errB ? `${id}-${r.id}-b` : undefined}
                        onChange={(e) => change(i, "b", e.target.value)}
                      />
                      {errB && (
                        <p id={`${id}-${r.id}-b`} className="mt-1 text-xs text-red-700">
                          {errB}
                        </p>
                      )}
                    </td>
                    <td className="py-1">
                      <Button variant="ghost" aria-label={removeLabel} onClick={() => props.onChange(props.rows.filter((x) => x.id !== r.id))}>
                        Remove
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {props.listError && <p className="text-xs text-red-700">{props.listError}</p>}
        <div className="flex items-center gap-3">
          <Button variant="secondary" disabled={full} onClick={() => props.onChange([...props.rows, row()])}>
            {props.addLabel}
          </Button>
          {full && <span className="text-xs text-slate-500">{props.maxNote}</span>}
        </div>
      </fieldset>
    </Card>
  );
}
