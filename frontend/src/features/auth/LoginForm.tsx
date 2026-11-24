"use client";

import { type FormEvent, useState } from "react";
import { CSRF_HEADERS, UNREACHABLE_TEXT, safeNext } from "@/lib/api";
import { goTo } from "@/lib/navigate";
import { Button, Field, Input } from "@/components/ui";

export function LoginForm({ next }: { next?: string }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { ...CSRF_HEADERS, "content-type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (res.ok) {
        goTo(safeNext(next));
        return;
      }
      if (res.status === 401) setError("Incorrect email or password.");
      else if (res.status === 429) {
        const seconds = Number(res.headers.get("retry-after")) || 60;
        setError(`Too many attempts. Try again in ${seconds} seconds.`);
      } else setError(UNREACHABLE_TEXT);
    } catch {
      setError(UNREACHABLE_TEXT);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <Field label="Email" htmlFor="email">
        <Input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      </Field>
      <Field label="Password" htmlFor="password">
        <Input id="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
      </Field>
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
      <Button type="submit" disabled={busy} className="w-full justify-center">
        {busy ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}
