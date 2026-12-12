import Link from "next/link";
import { Logo } from "@/components/brand";
import { GoogleSignIn } from "@/features/auth/GoogleSignIn";
import { LoginForm } from "@/features/auth/LoginForm";
import { firebaseWebConfig } from "@/lib/firebase";

export const metadata = { title: "Sign in · Tender Desk" };

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string }> }) {
  const { next } = await searchParams;
  const google = firebaseWebConfig() !== null;
  return (
    <div className="grid min-h-screen lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <div className="flex flex-col px-6 py-6 sm:px-10">
        <div className="flex items-center justify-between">
          <Logo href="/" />
          <Link href="/" className="text-[13.5px] text-ink-2 hover:text-ink">
            Back to home
          </Link>
        </div>
        <main className="mx-auto flex w-full max-w-[380px] flex-1 flex-col justify-center py-12">
          <h1 className="text-title-sm font-semibold text-ink">Sign in</h1>
          <p className="mb-8 mt-2 text-[14px] leading-relaxed text-ink-2">
            {google ? "Use your Google account or the account your admin created for you." : "Use the account your admin created for you."}
          </p>
          {google && <GoogleSignIn next={next} />}
          <LoginForm next={next} />
        </main>
        <p className="text-[12.5px] text-ink-3">Forgot your password? Ask your admin to reset it.</p>
      </div>

      {/* Quiet brand panel on wide screens */}
      <aside aria-hidden className="relative hidden overflow-hidden bg-navy lg:block">
        <div className="absolute inset-0 [background-image:linear-gradient(rgba(255,255,255,0.05)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,0.05)_1px,transparent_1px)] [background-size:48px_48px] [mask-image:radial-gradient(ellipse_80%_70%_at_60%_40%,#000_20%,transparent_85%)]" />
        <div className="absolute right-[-120px] top-[-120px] h-[480px] w-[480px] rounded-full bg-[radial-gradient(closest-side,rgba(225,154,11,0.22),transparent)]" />
        <div className="relative flex h-full flex-col justify-end p-14 text-white">
          <div className="mb-10 max-w-[420px] space-y-3">
            {[
              ["Closes today", "Supply of desktop computers and UPS", "bg-bad"],
              ["Closes tomorrow", "Construction of community hall, Ranchi", "bg-marigold"],
              ["Closes in 6 days", "AMC of CCTV surveillance at stations", "bg-ok"],
            ].map(([when, title, dot]) => (
              <div key={title} className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.04] px-4 py-3 backdrop-blur-sm">
                <span className={`h-2 w-2 shrink-0 rounded-full ${dot}`} />
                <span className="min-w-0 flex-1 truncate text-[13.5px] text-white/85">{title}</span>
                <span className="shrink-0 text-[12px] text-white/50">{when}</span>
              </div>
            ))}
          </div>
          <p className="max-w-[440px] text-[1.75rem] font-semibold leading-[1.2] tracking-[-0.035em]">Every tender your team should see, before it closes.</p>
        </div>
      </aside>
    </div>
  );
}
