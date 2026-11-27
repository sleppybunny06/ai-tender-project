import { Constellation, Footer, Logo } from "@/components/brand";
import { container } from "@/components/page";
import { CheckList, Eyebrow, cx } from "@/components/ui";
import { LoginForm } from "@/features/auth/LoginForm";

export const metadata = { title: "Sign in · Tender Desk" };

const STEPS = [
  {
    title: "Portals crawled for you",
    body: "GeM, CPPP and Jharkhand are checked at 7:00 am and 4:00 pm against your watch list of keywords and organisations.",
  },
  {
    title: "Shortlist what fits",
    body: "Filter by value, authority and closing date. Shortlist the promising ones and drop the rest in a click.",
  },
  {
    title: "Prepare the bid",
    body: "Track each tender from shortlisted to documents received and analysed, with every portal detail in one place.",
  },
];

const AT_A_GLANCE = [
  { key: "closing", title: "Closing countdown", body: "Each tender shows the days left until it closes, counted in IST, so nothing slips by." },
  { key: "money", title: "Value and EMD side by side", body: "Rupee amounts with Indian grouping, right in the list." },
  { key: "corrigendum", title: "Corrigendum alerts", body: "When new documents appear on the portal, the tender is flagged." },
];

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string }> }) {
  const { next } = await searchParams;
  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <header className="flex h-[72px] items-center px-6 lg:px-8">
        <Logo />
      </header>

      <main className="flex-1">
        <section className="relative overflow-hidden border-b border-line">
          <Constellation className="absolute inset-x-0 top-0 h-[460px] opacity-50 sm:opacity-100" />
          <div className={cx(container, "relative grid items-center gap-12 pb-20 pt-12 lg:grid-cols-[minmax(0,1fr)_400px] lg:gap-16 lg:pb-28 lg:pt-20")}>
            <div className="max-w-[620px] space-y-5">
              <Eyebrow>Government tenders</Eyebrow>
              <h1 className="text-display-sm font-medium text-ink sm:text-display">
                Every tender.
                <br />
                One desk.
              </h1>
              <p className="max-w-[480px] text-lead text-ink-2">
                GeM, CPPP and Jharkhand, crawled twice a day, so the team can shortlist, track and prepare bids in one place.
              </p>
            </div>

            <div className="rounded-xl border border-line bg-surface p-7 shadow-[0_2px_8px_rgba(0,0,0,0.04)]">
              <Eyebrow as="h2">Sign in</Eyebrow>
              <p className="mb-6 mt-2 text-[13.4px] leading-[1.7] text-ink-2">Sign in with the account your admin created for you.</p>
              <LoginForm next={next} />
            </div>
          </div>
        </section>

        <section className="py-20 lg:py-28">
          <div className={cx(container, "grid items-start gap-12 lg:grid-cols-2 lg:gap-16")}>
            <div className="space-y-10">
              <div className="space-y-4">
                <Eyebrow>How it works</Eyebrow>
                <h2 className="text-title-sm font-medium text-ink sm:text-title">
                  Three steps.
                  <br />
                  One shortlist.
                </h2>
              </div>
              <ol>
                {STEPS.map((step, i) => (
                  <li key={step.title} className="relative flex gap-5 pb-10 last:pb-0">
                    {i < STEPS.length - 1 && <span aria-hidden className="absolute bottom-0 left-4 top-8 w-px bg-line" />}
                    <span className="relative grid h-8 w-8 shrink-0 place-items-center rounded-full border border-line bg-surface text-[12px] font-medium text-ink-2">
                      {i + 1}
                    </span>
                    <div className="space-y-1.5 pt-1">
                      <p className="text-[15px] font-medium tracking-[-0.02em] text-ink">{step.title}</p>
                      <p className="max-w-[360px] text-[13.4px] leading-[1.7] text-ink-2">{step.body}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </div>

            <div className="rounded-xl border border-line bg-surface p-7 lg:mt-24">
              <Eyebrow as="h2">At a glance</Eyebrow>
              <CheckList className="mt-6" items={AT_A_GLANCE} />
            </div>
          </div>
        </section>
      </main>

      <Footer />
    </div>
  );
}
