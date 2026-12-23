import { PageBody, PageHeader } from "@/components/page";
import { UsageReport } from "@/features/ai/UsageReport";

export const metadata = { title: "AI usage · Tender Desk" };

export default function AiUsagePage() {
  return (
    <>
      <PageHeader
        eyebrow="Settings"
        title="AI usage"
        description="Claude calls made for your company: reading tenders and documents, assessments, form analysis, drafting and Ask AI. Costs are estimates from token counts."
      />
      <PageBody>
        <UsageReport />
      </PageBody>
    </>
  );
}
