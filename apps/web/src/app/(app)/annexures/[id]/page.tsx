import { BackLink, PageBody, PageHeader } from "@/components/page";
import { AnnexureReview } from "@/features/annexures/AnnexureReview";

export const metadata = { title: "Annexure · Tender Desk" };

export default async function AnnexurePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <>
      <PageHeader
        back={<BackLink href="/annexures">All annexures</BackLink>}
        eyebrow="Annexure"
        title="Review the filled annexure"
        description="Check every value and where it came from, fill the blanks, then download it."
      />
      <PageBody>
        <AnnexureReview id={id} />
      </PageBody>
    </>
  );
}
