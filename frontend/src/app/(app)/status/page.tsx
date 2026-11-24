import { CrawlRuns } from "@/features/status/CrawlRuns";

export const metadata = { title: "Crawl status · Tender Desk" };

export default function StatusPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-900">Crawl status</h1>
      <p className="max-w-3xl text-sm text-slate-600">
        Portals are crawled automatically at 7:00 am and 4:00 pm. A failed run doesn&apos;t change any stored tender; check the details for the reason.
      </p>
      <CrawlRuns />
    </div>
  );
}
