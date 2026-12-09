import { PageBody, PageHeader } from "@/components/page";
import { Card, CheckList, Eyebrow } from "@/components/ui";
import { ManualTenderForm } from "@/features/tenders/ManualTenderForm";

export const metadata = { title: "Add tender · Tender Desk" };

const GOOD_TO_KNOW = [
  { key: "title", title: "Only the title is required", body: "Fill in what you have now; the rest can wait." },
  { key: "ist", title: "Times are Indian Standard Time", body: "Enter the closing time exactly as the notice shows it." },
  { key: "portal", title: "Listed under Manual", body: "Use the Manual portal filter on Tenders to find hand-added ones." },
];

export default function NewTenderPage() {
  return (
    <>
      <PageHeader
        eyebrow="Workspace"
        title="Add a tender by hand"
        description="For tenders from portals the app doesn't crawl, or ones that arrived by email."
      />
      <PageBody>
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
          <ManualTenderForm />
          <Card className="sm:p-7">
            <Eyebrow as="h2">Good to know</Eyebrow>
            <CheckList className="mt-6" items={GOOD_TO_KNOW} />
          </Card>
        </div>
      </PageBody>
    </>
  );
}
