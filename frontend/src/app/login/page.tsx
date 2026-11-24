import { LoginForm } from "@/features/auth/LoginForm";

export const metadata = { title: "Sign in · Tender Desk" };

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string }> }) {
  const { next } = await searchParams;
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="mb-1 text-xl font-semibold text-slate-900">Tender Desk</h1>
        <p className="mb-6 text-sm text-slate-600">Sign in with the account your admin created for you.</p>
        <LoginForm next={next} />
      </div>
    </main>
  );
}
