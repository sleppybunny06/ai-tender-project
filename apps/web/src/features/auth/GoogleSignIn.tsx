"use client";

import { useState } from "react";
import { CSRF_HEADERS, UNREACHABLE_TEXT, safeNext } from "@/lib/api";
import { googleIdToken } from "@/lib/firebase";
import { goTo } from "@/lib/navigate";
import { Button } from "@/components/ui";

const NOT_INVITED = "This Google account isn't set up for Tender Desk. Ask your admin to add your email under Users.";
const TOO_MANY = "Too many sign-in attempts. Try again in a minute.";
const CANCELLED = "Google sign-in was cancelled.";

function GoogleMark() {
  return (
    <svg aria-hidden viewBox="0 0 48 48" className="h-[18px] w-[18px]">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}

export function GoogleSignIn({ next, signIn = googleIdToken }: { next?: string; signIn?: () => Promise<string> }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onClick() {
    setBusy(true);
    setError(null);
    try {
      let idToken: string;
      try {
        idToken = await signIn();
      } catch (err) {
        setError(err instanceof Error && err.message === "cancelled" ? CANCELLED : UNREACHABLE_TEXT);
        return;
      }
      const res = await fetch("/api/auth/google", {
        method: "POST",
        headers: { ...CSRF_HEADERS, "content-type": "application/json" },
        body: JSON.stringify({ id_token: idToken }),
      });
      if (res.ok) {
        goTo(safeNext(next));
        return;
      }
      setError(res.status === 403 ? NOT_INVITED : res.status === 429 ? TOO_MANY : UNREACHABLE_TEXT);
    } catch {
      setError(UNREACHABLE_TEXT);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mb-6">
      <Button variant="secondary" size="lg" className="w-full gap-2.5" disabled={busy} onClick={onClick}>
        <GoogleMark />
        {busy ? "Signing in…" : "Sign in with Google"}
      </Button>
      {error && (
        <p role="alert" className="mt-3 text-[13px] text-red-700">
          {error}
        </p>
      )}
      <div className="mt-6 flex items-center gap-3 text-[12.5px] text-ink-3">
        <span className="h-px flex-1 bg-line" />
        or with email
        <span className="h-px flex-1 bg-line" />
      </div>
    </div>
  );
}
