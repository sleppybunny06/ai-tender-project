"use client";

import { usePathname } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Button, Textarea, cx } from "@/components/ui";
import { CSRF_HEADERS, UNREACHABLE_TEXT } from "@/lib/api";
import { useAiStatus } from "./AiInsights";

type Message = { role: "user" | "assistant"; content: string };
type ChatEvent =
  | { type: "text"; text: string }
  | { type: "tool"; name: string; label: string }
  | { type: "error"; message: string }
  | { type: "done" };

const STORAGE_KEY = "tender-assistant";
const SUGGESTIONS_TENDER = ["Summarise this tender", "Are we eligible?", "Which documents are we missing?", "What is the EMD and is MSE exempt?"];
const SUGGESTIONS = ["Which tenders close this week?", "Show the best matches for us", "What should we work on today?"];

/** The tender open on screen, if any: its id goes with each question so "this tender" works. */
function useTenderId(): string | null {
  const path = usePathname();
  return path.match(/^\/tenders\/([0-9a-f-]{36})/)?.[1] ?? null;
}

/** Parses a server-sent event stream into events, calling `onEvent` for each. */
async function readEvents(res: Response, onEvent: (e: ChatEvent) => void) {
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      if (chunk.startsWith("data: ")) onEvent(JSON.parse(chunk.slice(6)) as ChatEvent);
    }
  }
}

export function Assistant() {
  const { data: status } = useAiStatus();
  const tenderId = useTenderId();
  const [open, setOpen] = useState(false);
  // The conversation survives page changes and reloads in this tab, not across tabs or sign-ins.
  // (Nothing renders before the AI status loads on the client, so this can't mismatch the server.)
  const [messages, setMessages] = useState<Message[]>(() =>
    typeof window === "undefined" ? [] : (JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "[]") as Message[]),
  );
  const [input, setInput] = useState("");
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-40)));
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, working]);

  if (!status) return null;
  const off = !status.enabled;

  async function ask(question: string) {
    const text = question.trim();
    if (!text || working) return;
    const history: Message[] = [...messages, { role: "user", content: text }];
    setMessages([...history, { role: "assistant", content: "" }]);
    setInput("");
    setError(null);
    setWorking("Thinking");
    const append = (more: string) =>
      setMessages((m) => [...m.slice(0, -1), { role: "assistant", content: m[m.length - 1].content + more }]);
    try {
      const res = await fetch("/api/backend/ai/chat", {
        method: "POST",
        credentials: "same-origin",
        headers: { ...CSRF_HEADERS, "content-type": "application/json", accept: "text/event-stream" },
        body: JSON.stringify({ messages: history.slice(-20), tender_id: tenderId }),
      });
      if (!res.ok || !res.body) {
        const body = (await res.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(typeof body?.detail === "string" ? body.detail : `Request failed (${res.status})`);
      }
      await readEvents(res, (e) => {
        if (e.type === "text") {
          setWorking(null);
          append(e.text);
        } else if (e.type === "tool") setWorking(e.label);
        else if (e.type === "error") setError(e.message);
      });
    } catch (e) {
      setError(e instanceof TypeError ? UNREACHABLE_TEXT : (e as Error).message);
    } finally {
      setWorking(null);
      // Drop an empty answer so the next question doesn't send it as history.
      setMessages((m) => (m[m.length - 1]?.content ? m : m.slice(0, -1)));
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void ask(input);
  }

  const suggestions = tenderId ? SUGGESTIONS_TENDER : SUGGESTIONS;

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-controls="assistant-panel"
        className="fixed bottom-5 right-5 z-40 inline-flex h-12 items-center gap-2 rounded-full bg-ink px-5 text-[14px] font-medium text-white shadow-raised transition hover:opacity-90"
      >
        <span aria-hidden>✦</span> {open ? "Close" : "Ask AI"}
      </button>

      {open && (
        <section
          id="assistant-panel"
          aria-label="Tender assistant"
          className="fixed bottom-20 right-5 z-40 flex max-h-[min(640px,calc(100vh-7rem))] w-[min(420px,calc(100vw-2.5rem))] flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-raised"
        >
          <header className="flex items-center justify-between border-b border-line px-5 py-3.5">
            <div>
              <p className="text-[14px] font-medium tracking-[-0.01em] text-ink">Tender assistant</p>
              <p className="text-[12px] text-ink-3">{tenderId ? "Knows the tender you have open" : "Ask about your tenders and documents"}</p>
            </div>
            {messages.length > 0 && (
              <Button variant="ghost" size="sm" onClick={() => setMessages([])} disabled={!!working}>
                New chat
              </Button>
            )}
          </header>

          <div className="flex-1 space-y-3 overflow-y-auto px-5 py-4" aria-live="polite">
            {off && (
              <p className="rounded-xl bg-subtle px-3.5 py-3 text-[13px] leading-relaxed text-ink-2">
                AI is not switched on for this server. Whoever runs it sets <code>ANTHROPIC_API_KEY</code> in the
                backend&apos;s environment (<code>apps/api/.env</code> locally) and restarts it.
              </p>
            )}
            {!off && messages.length === 0 && (
              <div className="space-y-2">
                <p className="text-[13px] text-ink-2">Answers cite the document and page. Try:</p>
                {suggestions.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => void ask(s)}
                    className="block w-full rounded-xl border border-line px-3.5 py-2 text-left text-[13.5px] text-ink hover:bg-subtle"
                  >
                    {s}
                  </button>
                ))}
              </div>
            )}
            {messages.map((m, i) =>
              m.content ? (
                <div
                  key={i}
                  className={cx(
                    "whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2.5 text-[13.5px] leading-relaxed",
                    m.role === "user" ? "ml-8 bg-ink text-white" : "mr-4 bg-subtle text-ink",
                  )}
                >
                  {m.content}
                </div>
              ) : null,
            )}
            {working && <p className="text-[12.5px] text-ink-3">{working}…</p>}
            {error && <p className="rounded-xl bg-red-50 px-3.5 py-2.5 text-[13px] text-red-700">{error}</p>}
            <div ref={endRef} />
          </div>

          <form onSubmit={submit} className="flex items-end gap-2 border-t border-line p-3">
            <Textarea
              aria-label="Your question"
              rows={2}
              value={input}
              maxLength={8000}
              placeholder={off ? "AI is off" : tenderId ? "Ask about this tender…" : "Ask about your tenders…"}
              disabled={off}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void ask(input);
                }
              }}
              className="min-h-0 flex-1 resize-none"
            />
            <Button type="submit" disabled={off || !input.trim() || !!working}>
              Send
            </Button>
          </form>
        </section>
      )}
    </>
  );
}
