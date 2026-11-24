import { WatchlistEditor } from "@/features/watchlist/WatchlistEditor";

export const metadata = { title: "Watch list · Tender Desk" };

export default function WatchlistPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-900">Watch list</h1>
      <p className="max-w-3xl text-sm text-slate-600">
        What the twice-daily crawl looks for. Changes apply from the next crawl; use Crawl status → Run now to apply them straight away.
      </p>
      <WatchlistEditor />
    </div>
  );
}
