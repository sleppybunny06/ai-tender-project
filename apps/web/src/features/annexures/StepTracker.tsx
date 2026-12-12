import { cx } from "@/components/ui";
import type { AnnexureStep, StepState } from "./types";

const STATE_TEXT: Record<StepState, string> = { waiting: "waiting", running: "in progress", done: "done", failed: "failed", attention: "needs you", stale: "changed, fill again" };

const DOT: Record<StepState, string> = {
  done: "border-ok bg-ok text-white",
  running: "border-accent bg-white text-accent",
  waiting: "border-line bg-white text-ink-3",
  failed: "border-bad bg-bad text-white",
  attention: "border-marigold bg-marigold text-white",
  stale: "border-marigold bg-white text-[#8a5600]",
};

function Mark({ state, n }: { state: StepState; n: number }) {
  if (state === "done") return <path d="M4.5 8.5l2.5 2.5 4.5-5.5" />;
  if (state === "failed") return <path d="M5 5l6 6M11 5l-6 6" />;
  if (state === "attention") return <path d="M8 4.5v4.5M8 11.25v.25" />;
  if (state === "stale") return <path d="M5 8h6" />;
  if (state === "running") return <circle cx="8" cy="8" r="2.25" className="animate-pulse" fill="currentColor" />;
  return (
    <text x="8" y="11" textAnchor="middle" fontSize="8" fill="currentColor" stroke="none">
      {n}
    </text>
  );
}

/** The current step: the first one not done. Its message is shown under the tracker. */
export function currentStep(steps: AnnexureStep[]): AnnexureStep {
  return steps.find((s) => s.state !== "done") ?? steps[steps.length - 1];
}

/** Read → Identified → Matched → Filled → Ready, each with its state; the current step's message underneath. */
export function StepTracker({ steps, compact = false }: { steps: AnnexureStep[]; compact?: boolean }) {
  const current = currentStep(steps);
  return (
    <div>
      <ol aria-label="Progress" className="flex flex-wrap items-center gap-x-1.5 gap-y-2">
        {steps.map((s, i) => (
          <li key={s.name} aria-label={`${s.label}: ${STATE_TEXT[s.state]}`} className="flex items-center gap-1.5">
            <span className={cx("grid h-5 w-5 place-items-center rounded-full border", DOT[s.state])}>
              <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" className="h-3.5 w-3.5">
                <Mark state={s.state} n={i + 1} />
              </svg>
            </span>
            {!compact && <span className={cx("text-[12.5px]", s.name === current.name ? "font-medium text-ink" : "text-ink-2")}>{s.label}</span>}
            {i < steps.length - 1 && <span aria-hidden className={cx("mx-1 h-px w-5", s.state === "done" ? "bg-ok" : "bg-line")} />}
          </li>
        ))}
      </ol>
      {!compact && current.message && (
        <p className={cx("mt-2 text-[12.5px]", current.state === "failed" ? "text-bad" : current.state === "attention" || current.state === "stale" ? "text-[#8a5600]" : "text-ink-2")}>
          {current.message}
        </p>
      )}
    </div>
  );
}
