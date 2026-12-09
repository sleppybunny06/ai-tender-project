"use client";

import useSWR from "swr";
import { cx } from "@/components/ui";
import { type ApiError, fetcher } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import type { StorageUsage } from "@/lib/types";

export const STORAGE_KEY = "storage/usage";

const BAR: Record<StorageUsage["level"], string> = { ok: "bg-ink", warn: "bg-warn", critical: "bg-bad" };

export function StorageMeter() {
  const { data } = useSWR<StorageUsage, ApiError>(STORAGE_KEY, fetcher);
  if (!data) return null; // the meter is a side note: nothing while loading or on error
  const pct = Math.min(100, Math.round(data.percent));
  return (
    <div className="w-full max-w-xs space-y-2">
      <p className="text-[12.5px] text-ink-2 tabular-nums">
        Storage: {formatBytes(data.used_bytes)} of {formatBytes(data.quota_bytes)} ({pct}%)
      </p>
      <div
        role="progressbar"
        aria-label="Storage used"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        className="h-1.5 overflow-hidden rounded-full bg-line"
      >
        <div className={cx("h-full rounded-full transition-[width]", BAR[data.level])} style={{ width: `${pct}%` }} />
      </div>
      {data.level === "warn" && <p className="text-[12.5px] text-amber-800">Storage is filling up</p>}
      {data.level === "critical" && (
        <p className="text-[12.5px] font-medium text-red-700">Storage almost full: ask your admin to move old files to the archive.</p>
      )}
    </div>
  );
}
