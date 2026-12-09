import Link from "next/link";
import type { ReactNode } from "react";
import { Eyebrow, cx } from "./ui";

// Page frame: a full-width header band (eyebrow, big title, grey lead) over a centred body.

export const container = "mx-auto w-full max-w-[1200px] px-6";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  back,
  size = "lg",
  children,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  back?: ReactNode;
  /** lg for section pages; md for long titles such as a tender's name. */
  size?: "lg" | "md";
  children?: ReactNode;
}) {
  return (
    <section className="relative overflow-hidden border-b border-line">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(55%_110%_at_70%_0%,rgba(99,102,241,0.07),transparent_70%)]"
      />
      <div className={cx(container, "relative pb-10 pt-10 sm:pb-12 sm:pt-14")}>
        {back && <div className="mb-6">{back}</div>}
        <div className="grid grid-cols-1 gap-x-10 gap-y-6 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
          <div className={cx("min-w-0 space-y-4", size === "lg" ? "max-w-[640px]" : "max-w-[820px]")}>
            {eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}
            <h1
              className={cx(
                "break-words font-medium text-ink",
                size === "lg" ? "text-display-sm sm:text-display" : "text-title-sm sm:text-title",
              )}
            >
              {title}
            </h1>
            {description && <div className="max-w-[620px] text-lead text-ink-2">{description}</div>}
            {children}
          </div>
          {actions && <div className="flex flex-wrap items-end gap-3">{actions}</div>}
        </div>
      </div>
    </section>
  );
}

export function PageBody({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx(container, "space-y-6 py-10", className)}>{children}</div>;
}

export function BackLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="group inline-flex items-center gap-1.5 text-[13.5px] text-ink-2 transition-colors hover:text-ink">
      <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 transition-transform group-hover:-translate-x-0.5">
        <path d="M12.5 8h-9M7.5 4 3.5 8l4 4" />
      </svg>
      {children}
    </Link>
  );
}
