import { PageBody, PageHeader } from "@/components/page";
import { UsersAdmin } from "@/features/users/UsersAdmin";

export const metadata = { title: "Users · Tender Desk" };

export default function UsersPage() {
  return (
    <>
      <PageHeader eyebrow="Settings" title="Users" description="Add teammates, change their role, and reset or revoke access." />
      <PageBody>
        <UsersAdmin />
      </PageBody>
    </>
  );
}
