import { TenderDetail } from "@/features/tenders/TenderDetail";

export default async function TenderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <TenderDetail id={id} />;
}
