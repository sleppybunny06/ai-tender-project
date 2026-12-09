"use client";

import { useEffect, useState } from "react";
import { cx } from "@/components/ui";
import { usePrefersReducedMotion } from "@/lib/motion";

// A looping, hand-built preview of the app: portals checked, a tender shortlisted, its documents read.
// Everything is HTML and CSS transitions; sample data only. It pauses on hover and doesn't auto-play
// for visitors who ask for reduced motion (they switch scenes with the tabs).

const SCENE_MS = 5200;
const SCENES = [
  { key: "find", label: "Portals checked" },
  { key: "shortlist", label: "Shortlist" },
  { key: "read", label: "Documents read" },
] as const;

const ROWS = [
  { portal: "GeM", title: "Supply of desktop computers and UPS for district offices", value: "₹48,20,000", days: "Closes in 3 days" },
  { portal: "CPPP", title: "Annual maintenance of CCTV surveillance at railway stations", value: "₹1,12,00,000", days: "Closes in 6 days" },
  { portal: "Jharkhand", title: "Construction of community hall, Block Office Ranchi", value: "₹2,35,40,000", days: "Closes tomorrow" },
  { portal: "GeM", title: "Hiring of manpower services, data entry operators", value: "₹36,00,000", days: "Closes in 9 days" },
];

const CHECKS = [
  { label: "EMD", value: "₹2,40,000, exemption for MSE" },
  { label: "Average turnover", value: "₹5 crore over the last 3 years" },
  { label: "Experience", value: "3 similar works in 7 years" },
  { label: "Certificates", value: "ISO 9001, GST, PAN" },
  { label: "Annexures", value: "4 forms to fill and sign" },
];

export function ProductDemo() {
  const [scene, setScene] = useState(0);
  const [paused, setPaused] = useState(false);
  const reduced = usePrefersReducedMotion();
  const [tick, setTick] = useState(0); // restarts the progress bar when a scene starts
  // How many times each scene has been entered. A scene is keyed by its count, so it replays from the
  // start when it comes in, and keeps its finished state while it fades out (no snap-back mid-fade).
  const [entries, setEntries] = useState([0, 0, 0]);
  const enter = (i: number) => {
    setScene(i);
    setTick((t) => t + 1);
    setEntries((e) => e.map((n, j) => (j === i ? n + 1 : n)));
  };

  useEffect(() => {
    if (paused || reduced) return;
    const id = window.setTimeout(() => {
      enter((scene + 1) % SCENES.length);
    }, SCENE_MS);
    return () => window.clearTimeout(id);
  }, [scene, paused, reduced, tick]);

  const go = (i: number) => {
    if (i !== scene) enter(i);
  };
  const current = SCENES[scene]!.key;

  return (
    <div onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)} className="relative">
      {/* Window */}
      <div className="overflow-hidden rounded-2xl border border-navy/10 bg-surface shadow-float ring-1 ring-white/60">
        <div className="flex h-9 items-center gap-1.5 border-b border-line-soft bg-subtle px-4">
          <span className="h-2.5 w-2.5 rounded-full bg-line-strong" />
          <span className="h-2.5 w-2.5 rounded-full bg-line-strong" />
          <span className="h-2.5 w-2.5 rounded-full bg-line-strong" />
          <span className="mx-auto rounded-md bg-surface px-3 py-0.5 text-[11px] text-ink-3 ring-1 ring-line-soft">tenderdesk.app/dashboard</span>
        </div>
        <div className="grid grid-cols-[56px_1fr] sm:grid-cols-[168px_1fr]">
          {/* Mini sidebar */}
          <div aria-hidden className="space-y-1 bg-navy p-2.5 sm:p-3">
            <div className="mb-4 flex items-center gap-2 px-1 pt-1">
              <span className="h-5 w-5 rounded bg-white" />
              <span className="hidden h-2 w-16 rounded bg-white/70 sm:block" />
            </div>
            {["Overview", "Tenders", "Documents", "Watch list", "Crawl status"].map((l, i) => {
              const on = (current === "read" ? 1 : current === "shortlist" ? 1 : 0) === i;
              return (
                <div key={l} className={cx("relative flex h-7 items-center gap-2 rounded-md px-2 transition-colors duration-500", on ? "bg-white/10" : "")}>
                  {on && <span className="absolute -left-2.5 top-1.5 bottom-1.5 w-[3px] rounded-r bg-marigold sm:-left-3" />}
                  <span className={cx("h-3 w-3 rounded-sm", on ? "bg-white/80" : "bg-white/30")} />
                  <span className={cx("hidden text-[11px] sm:block", on ? "text-white" : "text-white/50")}>{l}</span>
                </div>
              );
            })}
          </div>

          {/* Stage */}
          <div className="relative h-[300px] overflow-hidden bg-canvas sm:h-[318px]">
            <Scene active={current === "find"}>
              <FindScene key={entries[0]} />
            </Scene>
            <Scene active={current === "shortlist"}>
              <ShortlistScene key={entries[1]} active={current === "shortlist"} />
            </Scene>
            <Scene active={current === "read"}>
              <ReadScene key={entries[2]} />
            </Scene>
          </div>
        </div>
      </div>

      {/* Scene switcher: one centred pill with equal-width segments, so labels always sit centred
          over the same spot. The active segment fills left to right as its scene plays. */}
      <div
        role="tablist"
        aria-label="Product preview"
        className="mx-auto mt-6 grid w-full max-w-[480px] grid-cols-3 rounded-full border border-line bg-surface p-1 shadow-raised"
      >
        {SCENES.map((s, i) => {
          const on = i === scene;
          return (
            <button
              key={s.key}
              type="button"
              role="tab"
              aria-selected={on}
              onClick={() => go(i)}
              className={cx(
                "relative isolate overflow-hidden whitespace-nowrap rounded-full px-3 py-2 text-center text-[13px] font-medium transition-colors duration-200",
                on ? "bg-muted text-ink" : "text-ink-2 hover:text-ink",
              )}
            >
              {on && !paused && !reduced && (
                <span
                  key={tick}
                  aria-hidden
                  className="absolute inset-0 -z-10 origin-left bg-navy/[0.08]"
                  style={{ animation: `demo-progress ${SCENE_MS}ms linear forwards` }}
                />
              )}
              {s.label}
            </button>
          );
        })}
      </div>
      <style>{`@keyframes demo-progress { from { transform: scaleX(0) } to { transform: scaleX(1) } } @keyframes demo-grow { from { transform: scaleX(0) } }`}</style>
    </div>
  );
}

function Scene({ active, children }: { active: boolean; children: React.ReactNode }) {
  return (
    <div
      aria-hidden={!active}
      className={cx(
        "absolute inset-0 p-4 transition-[opacity,transform] duration-500 ease-[cubic-bezier(0.2,0.7,0.2,1)] sm:p-6",
        active ? "opacity-100" : "pointer-events-none -translate-y-1.5 opacity-0",
      )}
    >
      {children}
    </div>
  );
}

/** Children rise in one after another when their scene mounts (scenes remount on entry only). */
function stagger(i: number, base = 250, step = 220) {
  return { className: "animate-rise", style: { animationDelay: `${base + i * step}ms` } };
}

function FindScene() {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-[15px] font-medium tracking-[-0.02em] text-ink">Tenders</p>
          <p className="text-[11.5px] text-ink-2">GeM, CPPP and Jharkhand checked at 7:00 am</p>
        </div>
        <span style={stagger(4).style} className={cx(stagger(4).className, "rounded-full bg-ok/10 px-2.5 py-1 text-[11.5px] font-medium text-ok")}>
          +12 new today
        </span>
      </div>
      <div className="overflow-hidden rounded-xl border border-line bg-surface">
        {ROWS.map((r, i) => {
          const s = stagger(i);
          return (
            <div key={r.title} style={s.style} className={cx(s.className, "flex items-center gap-3 border-b border-line-soft px-3 py-2.5 last:border-0")}>
              <span className="w-[58px] shrink-0 text-[10.5px] font-medium text-ink-2">{r.portal}</span>
              <span className="min-w-0 flex-1 truncate text-[12px] text-ink">{r.title}</span>
              <span className="hidden shrink-0 text-[11.5px] tabular-nums text-ink-2 md:block">{r.value}</span>
              <span className="shrink-0 rounded-full border border-line px-2 py-0.5 text-[10.5px] text-ink">New</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ShortlistScene({ active }: { active: boolean }) {
  const [arrived, setArrived] = useState(false);
  const [clicked, setClicked] = useState(false);
  useEffect(() => {
    if (!active) return;
    const move = window.setTimeout(() => setArrived(true), 300);
    const click = window.setTimeout(() => setClicked(true), 1700);
    return () => {
      window.clearTimeout(move);
      window.clearTimeout(click);
    };
  }, [active]);
  const days = ["Today", "Wed", "Thu", "Fri", "Sat"];
  return (
    <div className="space-y-3">
      <p className="text-[15px] font-medium tracking-[-0.02em] text-ink">Closing this week</p>
      <div className="grid grid-cols-5 overflow-hidden rounded-xl border border-line bg-surface">
        {days.map((d, i) => (
          <div key={d} className={cx("h-[74px] border-line-soft p-2", i > 0 && "border-l", i < 2 && "bg-marigold-soft/50")}>
            <p className={cx("text-[10.5px]", i < 2 ? "text-[#8a5600]" : "text-ink-2")}>{d}</p>
            {(i === 1 || i === 3 || i === 4) && (
              <span style={stagger(i, 200, 140).style} className={cx(stagger(i, 200, 140).className, "mt-1.5 block h-6 rounded-md border border-line-soft bg-subtle")} />
            )}
          </div>
        ))}
      </div>
      <div className="relative rounded-xl border border-line bg-surface p-3.5">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-[12.5px] font-medium text-ink">Construction of community hall, Block Office Ranchi</p>
            <p className="mt-0.5 text-[11px] text-ink-2">Jharkhand · Rural Works Department · ₹2,35,40,000</p>
          </div>
          <span
            className={cx(
              "shrink-0 rounded-full border px-2 py-0.5 text-[10.5px] font-medium transition-colors duration-300",
              clicked ? "border-accent/20 bg-accent-soft text-accent" : "border-line text-ink",
            )}
          >
            {clicked ? "Shortlisted" : "New"}
          </span>
        </div>
        <div className="mt-3 flex gap-2">
          <span className={cx("min-w-[92px] rounded-md px-2.5 py-1 text-center text-[11px] font-medium transition-colors duration-300", clicked ? "bg-ok/10 text-ok" : "bg-navy text-white")}>
            {clicked ? "✓ Shortlisted" : "Shortlist"}
          </span>
          <span className="rounded-md px-2.5 py-1 text-[11px] text-ink-2">Drop</span>
        </div>
        {/* Cursor */}
        <svg
          aria-hidden
          viewBox="0 0 16 16"
          className={cx(
            "absolute left-[52px] top-[62px] h-4 w-4 drop-shadow transition-transform duration-[1200ms] ease-[cubic-bezier(0.3,0.7,0.2,1)]",
            arrived ? (clicked ? "scale-90" : "translate-0") : "translate-x-[260px] translate-y-[70px]",
          )}
        >
          <path d="M2 1.5 13 8l-4.75 1.2L6 14z" fill="#0e1a33" stroke="#fff" strokeWidth="1" strokeLinejoin="round" />
        </svg>
      </div>
    </div>
  );
}

function ReadScene() {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-[15px] font-medium tracking-[-0.02em] text-ink">What the documents ask for</p>
        <span className="text-[11px] text-ink-2">3 files read, 1 scanned</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-muted">
        <span className="block h-full origin-left rounded-full bg-ok" style={{ animation: "demo-grow 2600ms ease-out 200ms both" }} />
      </div>
      <ul className="divide-y divide-line-soft overflow-hidden rounded-xl border border-line bg-surface">
        {CHECKS.map((c, i) => {
          const s = stagger(i, 350, 380);
          return (
            <li key={c.label} style={s.style} className={cx(s.className, "flex items-center gap-3 px-3 py-2.5")}>
              <span className="grid h-4 w-4 shrink-0 place-items-center rounded-full bg-ok text-white">
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="h-2.5 w-2.5">
                  <path d="m3.5 8.5 3 3 6-7" />
                </svg>
              </span>
              <span className="w-[104px] shrink-0 text-[11.5px] text-ink-2">{c.label}</span>
              <span className="min-w-0 flex-1 truncate text-[12px] text-ink">{c.value}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
