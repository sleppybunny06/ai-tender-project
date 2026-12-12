import { PageBody, PageHeader } from "@/components/page";
import { TemplatesPage } from "@/features/drafting/TemplatesPage";

export const metadata = { title: "Templates · Tender Desk" };

export default function Templates() {
  return (
    <>
      <PageHeader
        eyebrow="Company"
        title="Templates"
        description="Standard letters, declarations and forms, filled from the company profile. For a tender, use Bid documents on the tender's page instead: there they are filled with the tender's details too."
      />
      <PageBody>
        <TemplatesPage />
      </PageBody>
    </>
  );
}
