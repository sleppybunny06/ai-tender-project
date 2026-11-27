"use client";

import { type FormEvent, useState } from "react";
import { Button, Card, ErrorPanel, Field, Input } from "@/components/ui";
import { type ApiError, apiSend } from "@/lib/api";
import { goTo } from "@/lib/navigate";
import type { Tender } from "@/lib/types";

const FIELDS = [
  { name: "title", label: "Title", required: true },
  { name: "reference_no", label: "Reference no." },
  { name: "authority", label: "Authority" },
  { name: "closing_at", label: "Closing date and time", type: "datetime-local", hint: "Indian Standard Time" },
  { name: "value_inr", label: "Value (₹)", inputMode: "decimal" as const },
  { name: "emd_inr", label: "EMD (₹)", inputMode: "decimal" as const },
  { name: "portal_url", label: "Portal link", type: "url" },
] as const;

type Values = Record<(typeof FIELDS)[number]["name"], string>;

export function ManualTenderForm() {
  const [values, setValues] = useState<Values>(() => Object.fromEntries(FIELDS.map((f) => [f.name, ""])) as Values);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    // Only filled fields are sent; the backend reads an offset-less closing time as IST.
    const body = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim() !== "").map(([k, v]) => [k, v.trim()]));
    try {
      const created = await apiSend<Tender>("POST", "tenders", body);
      goTo(`/tenders/${created.id}`);
    } catch (err) {
      setError((err as ApiError).detail);
      setBusy(false);
    }
  }

  return (
    <Card className="sm:p-7">
      <form onSubmit={onSubmit} className="grid grid-cols-1 gap-5 sm:grid-cols-2">
        {FIELDS.map((f) => (
          <div key={f.name} className={f.name === "title" || f.name === "portal_url" ? "sm:col-span-2" : ""}>
            <Field label={f.label} htmlFor={f.name} hint={"hint" in f ? f.hint : undefined}>
              <Input
                id={f.name}
                type={"type" in f ? f.type : "text"}
                inputMode={"inputMode" in f ? f.inputMode : undefined}
                required={"required" in f && f.required}
                value={values[f.name]}
                onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))}
              />
            </Field>
          </div>
        ))}
        {error && (
          <div className="sm:col-span-2">
            <ErrorPanel message={error} />
          </div>
        )}
        <div className="border-t border-line-soft pt-5 sm:col-span-2">
          <Button type="submit" disabled={busy}>
            {busy ? "Adding…" : "Add tender"}
          </Button>
        </div>
      </form>
    </Card>
  );
}
