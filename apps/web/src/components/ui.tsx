import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";

// Small Tailwind building blocks shared by every screen. Tokens (canvas, ink, line…) live in globals.css.

const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "danger" | "ghost";
type Size = "sm" | "md" | "lg";

const variants: Record<Variant, string> = {
  primary: "bg-navy text-white shadow-[0_1px_2px_rgba(14,26,51,0.2)] hover:bg-navy-2 disabled:opacity-40",
  secondary: "border border-line bg-surface text-ink hover:border-line-strong hover:bg-subtle disabled:opacity-50",
  danger: "border border-line bg-surface text-bad hover:border-red-200 hover:bg-red-50 disabled:opacity-50",
  ghost: "text-ink-2 hover:bg-muted hover:text-ink disabled:opacity-50",
};
const sizes: Record<Size, string> = {
  sm: "h-8 px-3 text-[13px]",
  md: "h-10 px-4 text-[14px]",
  lg: "h-11 px-5 text-[14.4px]",
};

/** Classes for anything that should look like a button (links included). */
export function buttonClass(variant: Variant = "primary", size: Size = "md", className?: string) {
  return cx(
    // Press feedback: a slight scale-down on click, so every button answers the same way.
    "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-medium tracking-[-0.01em] transition-[color,background-color,border-color,box-shadow,transform] duration-150 active:scale-[0.97] disabled:cursor-not-allowed disabled:active:scale-100",
    variants[variant],
    sizes[size],
    className,
  );
}

export function Button({
  variant = "primary",
  size = "md",
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }) {
  return <button type="button" {...props} className={buttonClass(variant, size, className)} />;
}

// One height for every input and dropdown, so forms line up and targets are easy to hit.
const control =
  "h-10 rounded-lg border border-line bg-surface px-3 text-[14px] text-ink shadow-[0_1px_2px_rgba(0,0,0,0.03)] outline-none transition-[border-color,box-shadow] placeholder:text-ink-3 hover:border-line-strong focus:border-accent/60 focus:ring-4 focus:ring-accent/10 disabled:bg-subtle disabled:text-ink-3 aria-[invalid=true]:border-red-400";

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={cx("w-full", control, className)} />;
}

export function Select({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={cx("select-chevron cursor-pointer", control, "pr-9", className)} />;
}

export function Textarea({ className, ...props }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={cx("w-full", control, "h-auto py-2 leading-relaxed", className)} />;
}

/** Native file input whose button matches our secondary buttons. */
export const fileInputClass =
  "block w-full text-[13px] text-ink-2 file:mr-3 file:h-10 file:cursor-pointer file:rounded-lg file:border file:border-solid file:border-line file:bg-surface file:px-4 file:text-[13px] file:font-medium file:text-ink file:transition-colors hover:file:bg-subtle";

export const labelClass = "block text-[13px] font-medium tracking-[-0.01em] text-ink";
export const smallLabelClass = "mb-1.5 block text-[12px] font-medium text-ink-2";

export function Field({ label, htmlFor, children, hint }: { label: string; htmlFor: string; children: ReactNode; hint?: string }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className={labelClass}>
        {label}
      </label>
      {children}
      {hint && <p className="text-[12px] text-ink-3">{hint}</p>}
    </div>
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <section className={cx("rounded-2xl border border-line bg-surface p-6 shadow-raised", className)}>{children}</section>;
}

/** Small quiet label above a heading or a group. */
export function Eyebrow({ children, className, as: Tag = "p" }: { children: ReactNode; className?: string; as?: "p" | "h2" | "span" }) {
  return <Tag className={cx("text-[13px] font-medium tracking-[-0.005em] text-ink-2", className)}>{children}</Tag>;
}

/** Card heading: a medium-weight title with an optional grey line under it. */
export function SectionTitle({ id, title, description }: { id?: string; title: ReactNode; description?: ReactNode }) {
  return (
    <div className="space-y-1">
      <h2 id={id} className="text-[15px] font-medium tracking-[-0.02em] text-ink">
        {title}
      </h2>
      {description && <p className="text-[13.4px] leading-[1.7] text-ink-2">{description}</p>}
    </div>
  );
}

type Tone = "slate" | "blue" | "amber" | "green" | "grey" | "red";
const tones: Record<Tone, { badge: string; dot: string }> = {
  slate: { badge: "border-line bg-surface text-ink", dot: "bg-ink" },
  blue: { badge: "border-accent/15 bg-accent-soft text-accent", dot: "bg-accent" },
  amber: { badge: "border-marigold/25 bg-marigold-soft text-[#8a5600]", dot: "bg-marigold" },
  green: { badge: "border-ok/20 bg-[#e7f5ee] text-ok", dot: "bg-ok" },
  grey: { badge: "border-line bg-subtle text-ink-2", dot: "bg-ink-3" },
  red: { badge: "border-red-200 bg-red-50 text-red-700", dot: "bg-bad" },
};

export function Badge({ tone = "slate", children }: { tone?: Tone; children: ReactNode }) {
  const t = tones[tone];
  return (
    <span className={cx("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[12px] font-medium leading-5", t.badge)}>
      <span aria-hidden className={cx("h-1.5 w-1.5 shrink-0 rounded-full", t.dot)} />
      {children}
    </span>
  );
}

function AlertIcon({ className }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className={cx("h-4 w-4 shrink-0", className)}>
      <circle cx="8" cy="8" r="6.25" />
      <path d="M8 4.75v3.75M8 10.9v.1" />
    </svg>
  );
}

export function ErrorPanel({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-center justify-between gap-4 rounded-xl border border-red-200 bg-red-50/70 px-4 py-3 text-[13.5px] text-red-800">
      <span className="flex items-start gap-2.5">
        <AlertIcon className="mt-0.5" />
        <span>{message}</span>
      </span>
      {onRetry && (
        <Button variant="secondary" size="sm" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

const noticeTones = {
  warn: { box: "border-amber-200 bg-amber-50/70 text-amber-900", icon: "text-warn" },
  info: { box: "border-indigo-100 bg-indigo-50/60 text-indigo-950", icon: "text-accent" },
};

/** A quiet heads-up that isn't an error (corrigendum published, empty watch list, a tip…). */
export function Notice({ children, tone = "warn" }: { children: ReactNode; tone?: keyof typeof noticeTones }) {
  const t = noticeTones[tone];
  return (
    <div className={cx("flex items-start gap-2.5 rounded-xl border px-4 py-3 text-[13.5px] leading-relaxed", t.box)}>
      <AlertIcon className={cx("mt-0.5", t.icon)} />
      <span>{children}</span>
    </div>
  );
}

export function CheckIcon() {
  return (
    <span aria-hidden className="mt-0.5 grid h-[22px] w-[22px] shrink-0 place-items-center rounded-full border border-line bg-canvas text-ink">
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3">
        <path d="m3.5 8.5 3 3 6-7" />
      </svg>
    </span>
  );
}

/** The "What you receive" list: a check in a circle, a title and an optional grey line. */
export function CheckList({ items, className }: { items: { key: string; title: ReactNode; body?: ReactNode }[]; className?: string }) {
  return (
    <ul className={cx("space-y-5", className)}>
      {items.map((item) => (
        <li key={item.key} className="flex gap-3.5">
          <CheckIcon />
          <div className="min-w-0 space-y-1">
            <p className="break-words text-[14px] font-medium tracking-[-0.01em] text-ink">{item.title}</p>
            {item.body && <p className="text-[13px] leading-[1.6] text-ink-2">{item.body}</p>}
          </div>
        </li>
      ))}
    </ul>
  );
}

// Tables: one look for every list screen.
// `relative` matters: without it, absolutely positioned bits inside the table (the sr-only "Actions"
// header) escape this scroll box and make the whole page scroll sideways on phones.
export function TableShell({ children }: { children: ReactNode }) {
  return <div className="relative overflow-x-auto rounded-2xl border border-line bg-surface shadow-raised">{children}</div>;
}
export const tableClass = {
  table: "min-w-full text-[13.5px]",
  thead: "border-b border-line bg-subtle/70",
  th: "whitespace-nowrap px-4 py-3 text-left text-[12px] font-medium text-ink-2",
  tbody: "divide-y divide-line-soft",
  tr: "transition-colors hover:bg-subtle/60",
  td: "px-4 py-3.5",
};

export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="px-6 py-14 text-center text-[13.5px] text-ink-2">{children}</p>;
}

/** One loading placeholder bar. Size it with className (h-4 w-40…). */
export function Skeleton({ className }: { className?: string }) {
  return <span aria-hidden className={cx("skeleton block", className)} />;
}

/** Announces loading to screen readers once, while the skeleton inside shows the shape of what's coming. */
export function Loading({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div role="status" aria-label={label} aria-busy="true" className={className}>
      <span className="sr-only">{label}</span>
      {children}
    </div>
  );
}

/** A few skeleton lines inside an existing card. */
export function LinesSkeleton({ label, lines = 3 }: { label: string; lines?: number }) {
  return (
    <Loading label={label} className="space-y-3">
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} className={cx("h-3", i % 3 === 2 ? "w-1/2" : i % 2 ? "w-4/5" : "w-full")} />
      ))}
    </Loading>
  );
}

/** Skeleton of a card with a title and a few lines: the default for panels. */
export function CardSkeleton({ label, lines = 3, className }: { label: string; lines?: number; className?: string }) {
  return (
    <Loading label={label} className={cx("rounded-2xl border border-line bg-surface p-6 shadow-raised", className)}>
      <Skeleton className="h-4 w-40" />
      <div className="mt-5 space-y-3">
        {Array.from({ length: lines }, (_, i) => (
          <Skeleton key={i} className={cx("h-3", i % 3 === 2 ? "w-1/2" : i % 2 ? "w-4/5" : "w-full")} />
        ))}
      </div>
    </Loading>
  );
}

/** Skeleton rows for a table body: matches the row height of real rows so nothing jumps. */
export function TableSkeleton({ label, rows = 6, cols = 5 }: { label: string; rows?: number; cols?: number }) {
  return (
    <Loading label={label} className="divide-y divide-line-soft">
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="grid items-center gap-6 px-4 py-4" style={{ gridTemplateColumns: `minmax(0,3fr) repeat(${cols - 1}, minmax(0,1fr))` }}>
          <div className="space-y-2">
            <Skeleton className="h-3.5 w-11/12" />
            <Skeleton className="h-3 w-1/2" />
          </div>
          {Array.from({ length: cols - 1 }, (_, c) => (
            <Skeleton key={c} className="h-3 w-3/4" />
          ))}
        </div>
      ))}
    </Loading>
  );
}

export { cx };
