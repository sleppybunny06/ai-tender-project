import { UsersAdmin } from "@/features/users/UsersAdmin";

export const metadata = { title: "Users · Tender Desk" };

export default function UsersPage() {
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold text-slate-900">Users</h1>
      <UsersAdmin />
    </div>
  );
}
