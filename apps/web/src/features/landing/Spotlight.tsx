"use client";

import { type ReactNode, useRef } from "react";
import { cx } from "@/components/ui";

/** A panel with a soft light that follows the pointer. CSS variables only: no re-renders on move. */
const TONES = {
  light: "border-line bg-surface shadow-raised before:bg-[radial-gradient(360px_circle_at_var(--x)_var(--y),rgba(47,91,211,0.08),transparent_70%)]",
  navy: "border-navy bg-navy text-white shadow-float before:bg-[radial-gradient(360px_circle_at_var(--x)_var(--y),rgba(255,255,255,0.10),transparent_70%)]",
  marigold:
    "border-marigold/30 bg-marigold-soft shadow-raised before:bg-[radial-gradient(360px_circle_at_var(--x)_var(--y),rgba(225,154,11,0.14),transparent_70%)]",
};

export function Spotlight({ children, className, tone = "light" }: { children: ReactNode; className?: string; tone?: keyof typeof TONES }) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <div
      ref={ref}
      onPointerMove={(e) => {
        const r = ref.current!.getBoundingClientRect();
        ref.current!.style.setProperty("--x", `${e.clientX - r.left}px`);
        ref.current!.style.setProperty("--y", `${e.clientY - r.top}px`);
      }}
      className={cx(
        "group relative overflow-hidden rounded-2xl border",
        "before:pointer-events-none before:absolute before:inset-0 before:opacity-0 before:transition-opacity before:duration-300 hover:before:opacity-100",
        TONES[tone],
        className,
      )}
    >
      {children}
    </div>
  );
}
