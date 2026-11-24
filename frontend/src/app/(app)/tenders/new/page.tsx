import { ManualTenderForm } from "@/features/tenders/ManualTenderForm";

export const metadata = { title: "Add tender · Tender Desk" };

export default function NewTenderPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-900">Add a tender by hand</h1>
      <p className="max-w-2xl text-sm text-slate-600">
        For tenders from portals the app doesn&apos;t crawl, or ones that arrived by email.
      </p>
      <ManualTenderForm />
    </div>
  );
}
