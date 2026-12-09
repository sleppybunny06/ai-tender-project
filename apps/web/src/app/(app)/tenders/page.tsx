"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { PageBody, PageHeader } from "@/components/page";
import { TableShell, TableSkeleton, buttonClass } from "@/components/ui";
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
        title="Tenders"
        description="Crawled from GeM, CPPP and Jharkhand twice a day. Shortlist what fits and drop the rest."
        actions={
          <Link href="/tenders/new" className={buttonClass("secondary", "md", "lg:hidden")}>
            Add a tender
          </Link>
        }
      />
      <PageBody>
        <Suspense
          fallback={
            <TableShell>
              <TableSkeleton label="Loading tenders" rows={8} cols={6} />
            </TableShell>
          }
        >
          <TendersInner />
        </Suspense>
      </PageBody>
    </>
  );
}
