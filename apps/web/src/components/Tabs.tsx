"use client";

import { useLayoutEffect, useRef } from "react";
import { cx } from "./ui";

/** Underline tabs whose indicator slides to the chosen tab. The indicator is moved by writing its
 *  style directly, so switching costs no extra render. */
export function Tabs<T extends string>({ items, value, onChange, label }: { items: { value: T; label: string }[]; value: T; onChange: (v: T) => void; label?: string }) {
  const list = useRef<HTMLDivElement>(null);
  const bar = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const move = () => {
      const tab = list.current?.querySelector<HTMLElement>('[aria-selected="true"]');
      if (!tab || !bar.current) return;
      bar.current.style.width = `${tab.offsetWidth}px`;
      bar.current.style.transform = `translateX(${tab.offsetLeft}px)`;
      bar.current.style.opacity = "1";
    };
    move();
    window.addEventListener("resize", move);
    return () => window.removeEventListener("resize", move);
  }, [value]);

  return (
    <div ref={list} role="tablist" aria-label={label} className="no-scrollbar relative flex gap-6 overflow-x-auto shadow-[inset_0_-1px_0_var(--color-line)]">
      {items.map((item) => {
        const selected = item.value === value;
        return (
          <button
            key={item.value || "all"}
            role="tab"
            type="button"
            aria-selected={selected}
            onClick={() => onChange(item.value)}
            className={cx("shrink-0 whitespace-nowrap pb-3 pt-1 text-[14px] tracking-[-0.01em] transition-colors duration-200", selected ? "text-ink" : "text-ink-2 hover:text-ink")}
          >
            {item.label}
          </button>
        );
      })}
      <span
        ref={bar}
        aria-hidden
        className="pointer-events-none absolute bottom-0 left-0 h-0.5 rounded-full bg-navy opacity-0 transition-[transform,width] duration-300 ease-[cubic-bezier(0.2,0.7,0.2,1)]"
      />
    </div>
  );
}
