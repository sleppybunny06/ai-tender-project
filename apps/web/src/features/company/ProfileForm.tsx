"use client";

import { type FormEvent, type ReactNode, useEffect, useId, useState } from "react";
import useSWR from "swr";
import { Button, Card, ErrorPanel, Input, Textarea, labelClass, CardSkeleton } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import type { CompanyProfile, FilledFrom, ProfileSuggestion } from "@/lib/types";
import { fieldLabel } from "./fieldLabels";

const MAX_TURNOVER = 10;
const MAX_NET_WORTH = 10;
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
type FormState = {
  text: Record<TextKey, string>;
  year: string;
  turnover: Row[];
  netWorth: Row[];
  /** Whether the backend knows net worth (older ones leave it out of the profile and refuse it in a PUT). */
  netWorthKnown: boolean;
  extras: Row[];
};
type RowList = "turnover" | "netWorth" | "extras";

let nextRowId = 1;
const row = (a = "", b = ""): Row => ({ id: nextRowId++, a, b });

function toState(p: CompanyProfile): FormState {
  const text = Object.fromEntries(TEXT_KEYS.map((k) => [k, p[k] ?? ""])) as Record<TextKey, string>;
  return {
    text,
    year: p.year_of_incorporation === null ? "" : String(p.year_of_incorporation),
    turnover: p.turnover.map((t) => row(t.year, t.amount_inr)),
    netWorth: (p.net_worth ?? []).map((t) => row(t.year, t.amount_inr)),
    netWorthKnown: p.net_worth !== undefined,
    extras: Object.entries(p.extras).map(([k, v]) => row(k, v)),
  };
}

/** The full PUT body. Blank text is sent as "" (the server stores it as empty). */
function toBody(s: FormState) {
  const extras: Record<string, string> = {};
  for (const r of s.extras) if (r.a.trim() || r.b.trim()) extras[r.a.trim()] = r.b;
  const years = (rows: Row[]) => rows.filter((r) => r.a.trim() || r.b.trim()).map((r) => ({ year: r.a.trim(), amount_inr: r.b.trim() }));
  const netWorth = years(s.netWorth);
  return {
    ...s.text,
    year_of_incorporation: s.year.trim() === "" ? null : Number(s.year),
    turnover: years(s.turnover),
    ...(s.netWorthKnown || netWorth.length > 0 ? { net_worth: netWorth } : {}),
    extras,
  };
}

const same = (a: FormState, b: FormState) => JSON.stringify(toBody(a)) === JSON.stringify(toBody(b));

export function ProfileForm() {
  const { data, error, mutate } = useSWR<CompanyProfile, ApiError>(PROFILE_KEY, fetcher);
  // Bumped when a suggestion is accepted, so the form starts again from the updated profile.
  const [version, setVersion] = useState(0);
  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;
  if (!data) return <CardSkeleton label="Loading the company profile" lines={8} />;
  return (
    <div className="space-y-6">
      <Suggestions
        onAccepted={(p) => {
          mutate(p, { revalidate: false });
          setVersion((v) => v + 1);
        }}
      />
      <Editor key={`${data.id}-${version}`} initial={data} onSaved={(p) => mutate(p, { revalidate: false })} />
    </div>
  );
}

function sourceHint(from: FilledFrom | undefined): string | undefined {
  if (!from) return undefined;
  const page = from.page ? `, page ${from.page}` : "";
  return `Filled from ${from.doc_type && from.doc_type !== "Other" ? from.doc_type : from.title}${page}${from.via === "ai" ? " (read by AI)" : ""}.`;
}

function Suggestions({ onAccepted }: { onAccepted: (p: CompanyProfile) => void }) {
  const { data, mutate } = useSWR<ProfileSuggestion[], ApiError>(`${PROFILE_KEY}/suggestions`, fetcher);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!data || data.length === 0) return null;

  async function accept(s: ProfileSuggestion) {
    const id = `${s.field}:${s.library_document_id}`;
    setBusy(id);
    setError(null);
    try {
      const updated = await apiSend<CompanyProfile>("POST", `${PROFILE_KEY}/suggestions/accept`, {
        field: s.field,
        library_document_id: s.library_document_id,
      });
      onAccepted(updated);
      await mutate();
    } catch (e) {
      setError((e as ApiError).detail);
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card className="sm:p-7">
      <h2 className="text-[15px] font-semibold tracking-[-0.01em] text-ink">Found in your documents</h2>
      <p className="mt-1 text-[13px] text-ink-2">
        These details were read from your company documents and differ from, or are missing in, the profile. Nothing is changed until you choose.
      </p>
      {error && <p role="alert" className="mt-3 text-[13px] text-bad">{error}</p>}
      <ul className="mt-4 divide-y divide-line-soft">
        {data.map((s) => {
          const id = `${s.field}:${s.library_document_id}`;
          return (
            <li key={id} className="flex flex-wrap items-start justify-between gap-3 py-3">
              <div className="min-w-0 text-[13px]">
                <div className="font-medium text-ink">
                  {fieldLabel(s.field)}: <span className="break-words">{String(s.value)}</span>
                </div>
                <div className="mt-0.5 text-ink-2">
                  From {s.doc_type && s.doc_type !== "Other" ? s.doc_type : s.title}
                  {s.page ? `, page ${s.page}` : ""}
                  {s.via === "ai" ? " (read by AI)" : ""}. The profile has: {s.current === null || s.current === "" ? "nothing" : String(s.current)}
                </div>
              </div>
              <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => accept(s)} aria-label={`Use ${fieldLabel(s.field)} from ${s.title}`}>
                {busy === id ? "Saving…" : "Use this"}
              </Button>
            </li>
          );
        })}
      </ul>
    </Card>
  );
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
  const setRows = (list: RowList, rows: Row[]) => update((s) => ({ ...s, [list]: rows }));
  /** "Filled from …" for a financial-year row, keyed like the backend's filled_from ("turnover:2024-25"). */
  const yearHint = (prefix: "turnover" | "net_worth", rows: Row[]) => (i: number) => {
    const year = rows[i]?.a.trim();
    return year ? sourceHint(initial.filled_from?.[`${prefix}:${year}`]) : undefined;
  };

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
      hint={[opts.hint, sourceHint(initial.filled_from?.[k])].filter(Boolean).join(". ") || undefined}
      type={opts.type}
      multiline={opts.multiline}
      maxLength={opts.maxLength}
    />
  );

  return (
    <form onSubmit={save} noValidate className="space-y-6">
      <Section title="Company" help="Legal name and registered address, as they should appear on bid forms.">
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

      <Section title="Identifiers" help="PAN, GSTIN and IFSC are checked for the right format when you save.">
        {text("pan", "PAN", { hint: "10 characters, e.g. ABCDE1234F", maxLength: 10 })}
        {text("gstin", "GSTIN", { hint: "15 characters", maxLength: 15 })}
        {text("cin", "CIN", { maxLength: 50 })}
        {text("udyam", "Udyam registration no.", { maxLength: 50 })}
      </Section>

      <Section title="Authorised signatory" help="The person who signs the bid documents.">
        {text("signatory_name", "Signatory name")}
        {text("signatory_designation", "Designation")}
      </Section>

      <Section title="Contact" help="Phone and email for the bid forms.">
        {text("phone", "Phone", { maxLength: 50 })}
        {text("email", "Email", { type: "email" })}
      </Section>

      <Section title="Bank (for refunds)" help="The account EMD and other refunds are paid into.">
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
        numeric
        hintFor={yearHint("turnover", state.turnover)}
      />

      <RowsSection
        title="Net worth"
        help="Net worth at the end of each financial year, as on the audited balance sheet or CA certificate."
        rows={state.netWorth}
        onChange={(rows) => setRows("netWorth", rows)}
        heads={["Financial year", "Net worth (₹)"]}
        labels={(i) => [`Net worth year ${i}`, `Net worth ${i} (₹)`, `Remove net worth year ${i}`]}
        placeholders={["2024-25", "5000000"]}
        errorFor={(i, part) => errors[`net_worth.${i}.${part === 0 ? "year" : "amount_inr"}`]}
        listError={errors.net_worth}
        empty="No net worth added yet."
        addLabel="Add net worth year"
        max={MAX_NET_WORTH}
        maxNote={`At most ${MAX_NET_WORTH} years.`}
        numeric
        hintFor={yearHint("net_worth", state.netWorth)}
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

      {formError && <ErrorPanel message={formError} />}
      {/* Stays in view while scrolling a long profile. */}
      <div className="sticky bottom-4 z-10 flex flex-wrap items-center gap-4 rounded-xl border border-line bg-surface/95 px-5 py-3 shadow-[0_2px_8px_rgba(0,0,0,0.06)] backdrop-blur-[8px]">
        <Button type="submit" disabled={busy}>
          {busy ? "Saving…" : "Save profile"}
        </Button>
        {saved && <span className="text-[13px] text-ok">Saved.</span>}
        {dirty && !busy && (
          <span className="inline-flex items-center gap-2 text-[13px] text-ink-2">
            <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-warn" />
            Unsaved changes
          </span>
        )}
      </div>
    </form>
  );
}

/** Settings row: title and help on the left, the fields on the right. The legend is floated so the
 *  fieldset can lay it out as a grid item; it still names the group. */
function SettingsRow({ title, help, children }: { title: string; help?: string; children: ReactNode }) {
  return (
    <Card className="sm:p-7">
      <fieldset className="grid grid-cols-1 gap-x-12 lg:grid-cols-[260px_minmax(0,1fr)] lg:grid-rows-[auto_1fr]">
        <legend className="float-left text-[15px] font-medium tracking-[-0.02em] text-ink lg:col-start-1 lg:row-start-1">{title}</legend>
        {help && <p className="mt-1 text-[13.4px] leading-[1.7] text-ink-2 lg:col-start-1 lg:row-start-2">{help}</p>}
        <div className="mt-5 min-w-0 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:mt-0">{children}</div>
      </fieldset>
    </Card>
  );
}

function Section({ title, help, children }: { title: string; help?: string; children: ReactNode }) {
  return (
    <SettingsRow title={title} help={help}>
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">{children}</div>
    </SettingsRow>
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
    <div className="space-y-1.5">
      <label htmlFor={id} className={labelClass}>
        {props.label}
      </label>
      {props.multiline ? (
        <Textarea {...common} rows={2} onChange={(e) => props.onChange(e.target.value)} className={props.error ? "border-red-400" : undefined} />
      ) : (
        <Input {...common} type={props.type ?? "text"} onChange={(e) => props.onChange(e.target.value)} className={props.error ? "border-red-400" : undefined} />
      )}
      {props.error ? (
        <p id={`${id}-error`} className="text-[12px] text-red-700">
          {props.error}
        </p>
      ) : (
        props.hint && (
          <p id={`${id}-hint`} className="text-[12px] text-ink-3">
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
  /** Amounts: a decimal keypad on phones. */
  numeric?: boolean;
  /** A grey line under a row, e.g. which document filled it. */
  hintFor?: (index: number) => string | undefined;
}) {
  const id = useId();
  const full = props.rows.length >= props.max;
  const change = (i: number, part: "a" | "b", v: string) => props.onChange(props.rows.map((r, j) => (j === i ? { ...r, [part]: v } : r)));

  return (
    <SettingsRow title={props.title} help={props.help}>
      <div className="space-y-4">
        {props.rows.length === 0 ? (
          <p className="text-[13.5px] text-ink-3">{props.empty}</p>
        ) : (
          <table className="w-full text-[13.5px]">
            <thead className="text-left">
              <tr>
                <th className="pb-2 pr-2 text-[12px] font-medium text-ink-2">{props.heads[0]}</th>
                <th className="pb-2 pr-2 text-[12px] font-medium text-ink-2">{props.heads[1]}</th>
                <th className="pb-2">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {props.rows.map((r, i) => {
                const [labelA, labelB, removeLabel] = props.labels(i + 1);
                const errA = props.errorFor(i, 0);
                const errB = props.errorFor(i, 1);
                const hint = props.hintFor?.(i);
                return (
                  <tr key={r.id} className="align-top">
                    <td className="py-1.5 pr-2">
                      <Input
                        aria-label={labelA}
                        value={r.a}
                        placeholder={props.placeholders[0]}
                        aria-invalid={errA ? true : undefined}
                        aria-describedby={errA ? `${id}-${r.id}-a` : undefined}
                        onChange={(e) => change(i, "a", e.target.value)}
                      />
                      {errA && (
                        <p id={`${id}-${r.id}-a`} className="mt-1 text-[12px] text-red-700">
                          {errA}
                        </p>
                      )}
                    </td>
                    <td className="py-1.5 pr-2">
                      <Input
                        aria-label={labelB}
                        value={r.b}
                        placeholder={props.placeholders[1]}
                        inputMode={props.numeric ? "decimal" : undefined}
                        aria-invalid={errB ? true : undefined}
                        aria-describedby={errB ? `${id}-${r.id}-b` : hint ? `${id}-${r.id}-hint` : undefined}
                        onChange={(e) => change(i, "b", e.target.value)}
                      />
                      {errB ? (
                        <p id={`${id}-${r.id}-b`} className="mt-1 text-[12px] text-red-700">
                          {errB}
                        </p>
                      ) : (
                        hint && (
                          <p id={`${id}-${r.id}-hint`} className="mt-1 text-[12px] text-ink-3">
                            {hint}
                          </p>
                        )
                      )}
                    </td>
                    <td className="w-px py-1.5">
                      <Button variant="ghost" size="sm" className="mt-0.5 hover:bg-red-50 hover:text-bad" aria-label={removeLabel} onClick={() => props.onChange(props.rows.filter((x) => x.id !== r.id))}>
                        Remove
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {props.listError && <p className="text-[12px] text-red-700">{props.listError}</p>}
        <div className="flex items-center gap-3">
          <Button variant="secondary" size="sm" disabled={full} onClick={() => props.onChange([...props.rows, row()])}>
            {props.addLabel}
          </Button>
          {full && <span className="text-[12px] text-ink-3">{props.maxNote}</span>}
        </div>
      </div>
    </SettingsRow>
  );
}
