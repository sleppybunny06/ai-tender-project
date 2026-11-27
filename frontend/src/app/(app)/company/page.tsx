import { ProfileForm } from "@/features/company/ProfileForm";

export const metadata = { title: "Company profile · Tender Desk" };

export default function CompanyPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-900">Company profile</h1>
      <p className="max-w-3xl text-sm text-slate-600">
        The details annexures and bid forms are filled from. Keep them current: PAN, GSTIN and IFSC are checked for the right format when
        you save.
      </p>
      <ProfileForm />
    </div>
  );
}
