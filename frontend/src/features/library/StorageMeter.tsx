"use client";

import useSWR from "swr";
import { cx } from "@/components/ui";
import { type ApiError, fetcher } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import type { StorageUsage } from "@/lib/types";

export const STORAGE_KEY = "storage/usage";

const BAR: Record<StorageUsage["level"], string> = { ok: "bg-blue-600", warn: "bg-amber-500", critical: "bg-red-600" };

export function StorageMeter() {
  const { data } = useSWR<StorageUsage, ApiError>(STORAGE_KEY, fetcher);
  if (!data) return null; // the meter is a side note: nothing while loading or on error
  const pct = Math.min(100, Math.round(data.percent));
  return (
    <div className="max-w-md space-y-1 text-sm">
      <p className="text-slate-700">
        Storage: {formatBytes(data.used_bytes)} of {formatBytes(data.quota_bytes)} ({pct}%)
      </p>
      <div
        role="progressbar"
        aria-label="Storage used"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        className="h-2 overflow-hidden rounded-full bg-slate-200"
      >
        <div className={cx("h-2 rounded-full", BAR[data.level])} style={{ width: `${pct}%` }} />
      </div>
      {data.level === "warn" && <p className="text-amber-800">Storage is filling up</p>}
      {data.level === "critical" && (
        <p className="font-medium text-red-700">Storage almost full: ask your admin to move old files to the archive.</p>
      )}
    </div>
  );
}
