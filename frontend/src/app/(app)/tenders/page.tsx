"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { PageBody, PageHeader } from "@/components/page";
import { buttonClass } from "@/components/ui";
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
    <>
      <PageHeader
        eyebrow="Workspace"
        title="Tenders"
        description="Crawled from GeM, CPPP and Jharkhand twice a day. Shortlist what fits and drop the rest."
        actions={
          <Link href="/tenders/new" className={buttonClass("secondary")}>
            Add a tender
          </Link>
        }
      />
      <PageBody>
        <Suspense fallback={<p className="text-[13.5px] text-ink-2">Loading…</p>}>
          <TendersInner />
        </Suspense>
      </PageBody>
    </>
  );
}
