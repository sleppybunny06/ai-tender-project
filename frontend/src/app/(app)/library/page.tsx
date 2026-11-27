import { PageBody, PageHeader } from "@/components/page";
import { LibraryPage } from "@/features/library/LibraryPage";

export const metadata = { title: "Company documents · Tender Desk" };

export default function Library() {
  return (
    <>
      <PageHeader
        eyebrow="Company"
        title="Company documents"
        description="Certificates and records the company reuses across bids: GST, PAN, turnover, experience and so on. Removing a document hides it here; the file itself is kept on record."
      />
      <PageBody>
        <LibraryPage />
      </PageBody>
    </>
  );
}
