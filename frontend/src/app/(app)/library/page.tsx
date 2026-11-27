import { LibraryPage } from "@/features/library/LibraryPage";

export const metadata = { title: "Company documents · Tender Desk" };

export default function Library() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-900">Company documents</h1>
      <p className="max-w-3xl text-sm text-slate-600">
        Certificates and records the company reuses across bids: GST, PAN, turnover, experience and so on. Removing a document hides it
        here; the file itself is kept on record.
      </p>
      <LibraryPage />
    </div>
  );
}
