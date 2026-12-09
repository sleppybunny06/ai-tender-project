import Link from "next/link";
import { cx } from "./ui";

export function LogoMark({ inverted = false }: { inverted?: boolean }) {
  return (
    <span aria-hidden className={cx("grid h-7 w-7 shrink-0 place-items-center rounded-md", inverted ? "bg-white text-navy" : "bg-navy text-white")}>
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
        <path d="M9.5 1.75H4.25a1 1 0 0 0-1 1v10.5a1 1 0 0 0 1 1h7.5a1 1 0 0 0 1-1V4.75z" />
        <path d="M9.5 1.75v3h3M5.75 8.5h4.5M5.75 11h3" />
      </svg>
    </span>
  );
}

export function Logo({ href }: { href?: string }) {
  const inner = (
    <>
      <LogoMark />
      <span className="text-[15px] font-semibold tracking-[-0.02em] text-ink">Tender Desk</span>
    </>
  );
  return href ? (
    <Link href={href} className="inline-flex items-center gap-2 rounded-md">
      {inner}
    </Link>
  ) : (
    <span className="inline-flex items-center gap-2">{inner}</span>
  );
}
