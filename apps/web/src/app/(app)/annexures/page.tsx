import { PageBody, PageHeader } from "@/components/page";
import { AnnexuresPage } from "@/features/annexures/AnnexuresPage";

export const metadata = { title: "Annexures · Tender Desk" };

export default async function Annexures({ searchParams }: { searchParams: Promise<{ tender_id?: string }> }) {
  const { tender_id } = await searchParams;
  return (
    <>
      <PageHeader
        eyebrow="Work"
        title="Annexures"
        description="Tender forms filled from your company's details: upload one, follow each step, check what it found and fill in what it couldn't, then download Word or PDF."
      />
      <PageBody>
        <AnnexuresPage tenderId={tender_id} />
      </PageBody>
    </>
  );
}
