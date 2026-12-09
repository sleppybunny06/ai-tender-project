import { PageBody, PageHeader } from "@/components/page";
import { ProfileForm } from "@/features/company/ProfileForm";

export const metadata = { title: "Company profile · Tender Desk" };

export default function CompanyPage() {
  return (
    <>
      <PageHeader
        eyebrow="Company"
        title="Company profile"
        description="The details annexures and bid forms are filled from. Keep them current: PAN, GSTIN and IFSC are checked for the right format when you save."
      />
      <PageBody>
        <ProfileForm />
      </PageBody>
    </>
  );
}
