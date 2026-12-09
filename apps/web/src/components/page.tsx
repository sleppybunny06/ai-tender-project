import Link from "next/link";
import type { ReactNode } from "react";
import { Eyebrow, cx } from "./ui";

// Page frame: a full-width header band (eyebrow, big title, grey lead) over a centred body.

export const container = "mx-auto w-full max-w-[1240px] px-5 sm:px-8 lg:px-10";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
  back,
  children,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  back?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <section>
      <div className={cx(container, "pb-2 pt-8 sm:pt-10")}>
        {back && <div className="mb-6">{back}</div>}
        <div className="grid grid-cols-1 gap-x-10 gap-y-6 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
          <div className="min-w-0 max-w-[680px] space-y-2.5">
            {eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}
            <h1 className="break-words text-title-sm font-medium text-ink sm:text-title">
              {title}
            </h1>
            {description && <div className="max-w-[640px] text-[14.5px] leading-relaxed text-ink-2">{description}</div>}
            {children}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-3">{actions}</div>}
        </div>
      </div>
    </section>
  );
}

export function PageBody({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx(container, "space-y-6 pb-14 pt-6", className)}>{children}</div>;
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
