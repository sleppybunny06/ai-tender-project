import { PageBody, PageHeader } from "@/components/page";
import { CrawlRuns } from "@/features/status/CrawlRuns";

export const metadata = { title: "Crawl status · Tender Desk" };

export default function StatusPage() {
  return (
    <>
      <PageHeader
        eyebrow="Operations"
        title="Crawl status"
        description="Portals are crawled automatically at 7:00 am and 4:00 pm. A failed run doesn't change any stored tender; check the details for the reason."
      />
      <PageBody>
        <CrawlRuns />
      </PageBody>
    </>
  );
}
