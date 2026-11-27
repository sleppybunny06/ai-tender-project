import { PageBody, PageHeader } from "@/components/page";
import { WatchlistEditor } from "@/features/watchlist/WatchlistEditor";

export const metadata = { title: "Watch list · Tender Desk" };

export default function WatchlistPage() {
  return (
    <>
      <PageHeader
        eyebrow="Settings"
        title="Watch list"
        description="What the twice-daily crawl looks for. Changes apply from the next crawl; use Crawl status → Run now to apply them straight away."
      />
      <PageBody>
        <WatchlistEditor />
      </PageBody>
    </>
  );
}
