"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { TenderList } from "@/features/tenders/TenderList";

function TendersInner() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  return (
    <TenderList
      initialQuery={params.toString()}
      onQueryChange={(qs) => router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })}
    />
  );
}

export default function TendersPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-900">Tenders</h1>
      <Suspense fallback={<p className="text-sm text-slate-500">Loading…</p>}>
        <TendersInner />
      </Suspense>
    </div>
  );
}
