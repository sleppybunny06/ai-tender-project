import { cookies } from "next/headers";
import Link from "next/link";
import { Logo } from "@/components/brand";
import { buttonClass, cx } from "@/components/ui";
import { ProductDemo } from "@/features/landing/ProductDemo";
import { Reveal } from "@/features/landing/Reveal";
import { Spotlight } from "@/features/landing/Spotlight";
import { ACCESS_COOKIE, REFRESH_COOKIE } from "@/lib/backend.server";

export const metadata = {
  title: "Tender Desk · Government tenders, found and read for your bid team",
  description: "Tender Desk checks GeM, CPPP and Jharkhand twice a day, matches tenders to your watch list and reads the documents for you.",
};

const wrap = "mx-auto w-full max-w-[1180px] px-5 sm:px-8";

const STEPS = [
  {
    title: "Tell it what you bid on",
    body: "Add keywords, GeM categories and the departments you work with. That's your watch list.",
  },
  {
    title: "Portals are checked for you",
    body: "At 7:00 am and 4:00 pm, GeM, CPPP and Jharkhand eProcurement are searched and new matches land in one list.",
  },
  {
    title: "Shortlist, then read in minutes",
    body: "Fetch the documents with the Chrome extension. Tender Desk reads them, scanned pages included, and lists what the bid needs.",
  },
];

const FAQ: [string, string][] = [
  [
    "Is Tender Desk a government portal?",
    "No. It reads public tender listings from GeM, CPPP and Jharkhand eProcurement and links back to them. Bids are still submitted and signed on the portal itself.",
  ],
  [
    "Does it submit bids for us?",
    "No. It helps your team find, shortlist and read tenders and get the paperwork ready. Submission stays with you, on the portal.",
  ],
  [
    "How does it get the tender documents?",
    "Some portals ask for a sign-in or a captcha before downloads. A team member opens the tender on the portal, and the Chrome extension sends each downloaded file to the right tender in Tender Desk.",
  ],
  [
    "Who can see our documents?",
    "Only signed-in members of your team. Files are kept in private storage, and admins decide who has an account.",
  ],
  [
    "Can it read scanned or Hindi documents?",
    "Yes. Scanned pages are read with OCR in English and Hindi. Scans take a little longer than digital PDFs.",
  ],
];

const SECURITY = [
  { title: "Sessions you can revoke", body: "Sign-in tokens live in secure, httpOnly cookies. An admin can sign anyone out of every device." },
  { title: "Brute force and floods blocked", body: "Sign-in attempts and requests are rate limited per person and per network." },
  { title: "Private document storage", body: "Bid documents sit in a private bucket and are only served to your signed-in team." },
  { title: "Roles for the team", body: "Admins add and remove people. Members work on tenders without touching settings." },
];

export default async function LandingPage() {
  const jar = await cookies();
  const signedIn = !!(jar.get(ACCESS_COOKIE) || jar.get(REFRESH_COOKIE));
  const primary = signedIn ? { href: "/dashboard", label: "Open your dashboard" } : { href: "/login", label: "Sign in" };

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-40 border-b border-line/70 bg-canvas/80 backdrop-blur-md">
        <div className={cx(wrap, "flex h-16 items-center justify-between")}>
          <Logo href="/" />
          <nav aria-label="Main" className="flex items-center gap-1 sm:gap-6">
            <a href="#how" className="hidden text-[14px] text-ink-2 hover:text-ink sm:inline">
              How it works
            </a>
            <a href="#security" className="hidden text-[14px] text-ink-2 hover:text-ink sm:inline">
              Security
            </a>
            <Link href={primary.href} className={buttonClass("primary", "md")}>
              {primary.label}
            </Link>
          </nav>
        </div>
      </header>

      <main>
        {/* Hero */}
        <section className="relative overflow-hidden">
          <div
            aria-hidden
            className="pointer-events-none absolute inset-0 [background-image:linear-gradient(var(--color-line-soft)_1px,transparent_1px),linear-gradient(90deg,var(--color-line-soft)_1px,transparent_1px)] [background-size:56px_56px] [mask-image:radial-gradient(ellipse_70%_60%_at_50%_0%,#000_30%,transparent_80%)]"
          />
          <div aria-hidden className="pointer-events-none absolute left-1/2 top-[-280px] h-[560px] w-[900px] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,rgba(47,91,211,0.14),transparent)]" />

          <div className={cx(wrap, "relative pb-20 pt-16 sm:pt-24 lg:pb-28")}>
            <div className="mx-auto max-w-[780px] text-center">
              <p className="animate-rise inline-flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1 text-[12.5px] text-ink-2 shadow-raised">
                <span className="h-1.5 w-1.5 rounded-full bg-ok" />
                GeM, CPPP and Jharkhand checked twice a day
              </p>
              <h1 className="animate-rise mt-6 text-[2.6rem] font-semibold leading-[1.04] tracking-[-0.045em] text-ink [animation-delay:80ms] sm:text-[4rem]">
                Government tenders, found and read for your bid team.
              </h1>
              <p className="animate-rise mx-auto mt-6 max-w-[600px] text-[17px] leading-[1.65] text-ink-2 [animation-delay:160ms]">
                Tender Desk matches new tenders to what you bid on and reads their documents, so you see the EMD, eligibility and annexures
                before you open a single PDF.
              </p>
              <div className="animate-rise mt-9 flex flex-col justify-center gap-3 [animation-delay:240ms] sm:flex-row">
                <Link href={primary.href} className={buttonClass("primary", "lg", "h-12 px-6 text-[15px]")}>
                  {primary.label}
                </Link>
                <a href="#how" className={buttonClass("secondary", "lg", "h-12 px-6 text-[15px]")}>
                  See how it works
                </a>
              </div>
            </div>

            <div className="animate-rise mx-auto mt-16 max-w-[980px] [animation-delay:360ms]">
              <ProductDemo />
            </div>
          </div>
        </section>


        {/* Facts strip: what the product does, in numbers that are true */}
        <section aria-label="At a glance" className="border-t border-line bg-surface/70">
          <dl className={cx(wrap, "grid grid-cols-2 divide-line py-8 md:grid-cols-4 md:divide-x")}>
            {[
              ["3 portals", "GeM, CPPP and Jharkhand eProcurement"],
              ["Twice a day", "Checked at 7:00 am and 4:00 pm IST"],
              ["English and Hindi", "Scanned notices read with OCR"],
              ["Up to 25 MB a file", "PDF, Word, Excel, images and ZIP"],
            ].map(([k, v]) => (
              <div key={k} className="px-2 py-3 md:px-8 md:first:pl-0">
                <dt className="text-[17px] font-semibold tracking-[-0.02em] text-ink">{k}</dt>
                <dd className="mt-1 text-[13.5px] leading-snug text-ink-2">{v}</dd>
              </div>
            ))}
          </dl>
        </section>

        {/* How it works: a real sequence, so it's numbered */}
        <section id="how" className="scroll-mt-16 border-b border-line bg-surface py-20 lg:py-28">
          <div className={wrap}>
            <div className="max-w-[560px]">
              <h2 className="text-[2rem] font-semibold leading-[1.1] tracking-[-0.04em] text-ink sm:text-[2.5rem]">From portal to bid file in three steps</h2>
              <p className="mt-4 text-[16px] leading-relaxed text-ink-2">No more opening three portals every morning and copying rows into a spreadsheet.</p>
            </div>
            <ol className="mt-14 grid gap-10 md:grid-cols-3 md:gap-8">
              {STEPS.map((s, i) => (
                <li key={s.title}>
                  <Reveal delay={i * 120}>
                    <div className="flex items-center gap-3">
                      <span className="grid h-9 w-9 place-items-center rounded-full bg-navy text-[14px] font-semibold tabular-nums text-white">{i + 1}</span>
                      {i < STEPS.length - 1 && <span aria-hidden className="hidden h-px flex-1 bg-gradient-to-r from-line-strong to-transparent md:block" />}
                    </div>
                    <h3 className="mt-5 text-[17px] font-semibold tracking-[-0.02em] text-ink">{s.title}</h3>
                    <p className="mt-2 max-w-[340px] text-[14.5px] leading-[1.7] text-ink-2">{s.body}</p>
                  </Reveal>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* What the team gets: sizes follow importance */}
        <section className="py-20 lg:py-28">
          <div className={wrap}>
            <h2 className="max-w-[620px] text-[2rem] font-semibold leading-[1.1] tracking-[-0.04em] text-ink sm:text-[2.5rem]">
              Built around the closing date
            </h2>
            <div className="mt-12 grid gap-4 md:grid-cols-6">
              <Spotlight className="p-7 md:col-span-4">
                <h3 className="text-[17px] font-semibold tracking-[-0.02em]">The week ahead at a glance</h3>
                <p className="mt-2 max-w-[440px] text-[14.5px] leading-[1.7] text-ink-2">
                  Every open tender sits on the day it closes, counted in IST. Today and tomorrow are marked, so nothing slips.
                </p>
                <div aria-hidden className="mt-7 grid grid-cols-7 overflow-hidden rounded-xl border border-line-soft">
                  {["Today", "Thu", "Fri", "Sat", "Mon", "Tue", "Wed"].map((d, i) => (
                    <div key={d} className={cx("h-24 p-2", i > 0 && "border-l border-line-soft", i < 2 && "bg-marigold-soft/60")}>
                      <p className={cx("text-[11px]", i < 2 ? "text-[#8a5600]" : "text-ink-3")}>{d}</p>
                      {[1, 2, 4, 6].includes(i) && <span className="mt-2 block h-5 rounded border border-line-soft bg-subtle" />}
                      {[1, 4].includes(i) && <span className="mt-1 block h-5 rounded border border-line-soft bg-subtle" />}
                    </div>
                  ))}
                </div>
              </Spotlight>
              <Spotlight tone="marigold" className="p-7 md:col-span-2">
                <h3 className="text-[17px] font-semibold tracking-[-0.02em]">Corrigendum alerts</h3>
                <p className="mt-2 text-[14.5px] leading-[1.7] text-ink-2">When a portal publishes new documents for a tender you follow, it’s flagged on the tender.</p>
                <p aria-hidden className="mt-7 rounded-xl border border-marigold/30 bg-surface px-4 py-3 text-[13px] text-[#8a5600]">
                  New documents were published for this tender.
                </p>
              </Spotlight>
              <Spotlight tone="navy" className="p-7 md:col-span-2">
                <h3 className="text-[17px] font-semibold tracking-[-0.02em]">Rupees as you read them</h3>
                <p className="mt-2 text-[14.5px] leading-[1.7] text-white/65">Value, EMD and tender fee side by side, with Indian digit grouping.</p>
                <p aria-hidden className="mt-8 text-[2.1rem] font-semibold tabular-nums tracking-[-0.04em]">₹2,35,40,000</p>
              </Spotlight>
              <Spotlight className="p-7 md:col-span-4">
                <h3 className="text-[17px] font-semibold tracking-[-0.02em]">Company papers, matched to each bid</h3>
                <p className="mt-2 max-w-[460px] text-[14.5px] leading-[1.7] text-ink-2">
                  Keep your certificates in one library. When a tender asks for a document, the checklist points to the one you already have.
                </p>
                <ul aria-hidden className="mt-6 flex flex-wrap gap-2">
                  {["GST registration", "PAN", "ISO 9001", "Turnover certificate", "Experience certificates", "MSE registration"].map((d, i) => (
                    <li
                      key={d}
                      className={cx(
                        "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[12.5px]",
                        i < 4 ? "border-ok-line bg-ok-soft text-ok-ink" : "border-line bg-subtle text-ink-2",
                      )}
                    >
                      {i < 4 ? "✓" : "+"} {d}
                    </li>
                  ))}
                </ul>
              </Spotlight>
            </div>
          </div>
        </section>

        {/* Security */}
        <section id="security" className="scroll-mt-16 bg-navy py-20 text-white lg:py-28">
          <div className={cx(wrap, "grid gap-12 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] lg:gap-20")}>
            <div>
              <h2 className="text-[2rem] font-semibold leading-[1.1] tracking-[-0.04em] sm:text-[2.5rem]">Your bid data stays yours</h2>
              <p className="mt-4 max-w-[420px] text-[16px] leading-relaxed text-white/65">
                Pricing, turnover and experience certificates are sensitive. Tender Desk is built so only your team sees them.
              </p>
            </div>
            <ul className="grid gap-x-10 gap-y-9 sm:grid-cols-2">
              {SECURITY.map((s) => (
                <li key={s.title} className="border-t border-white/15 pt-5">
                  <h3 className="text-[15.5px] font-semibold tracking-[-0.015em]">{s.title}</h3>
                  <p className="mt-2 text-[14px] leading-[1.7] text-white/60">{s.body}</p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Questions people ask before they sign up */}
        <section id="faq" className="scroll-mt-16 border-t border-line bg-surface py-20 lg:py-28">
          <div className={cx(wrap, "grid gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)] lg:gap-20")}>
            <h2 className="text-[2rem] font-semibold leading-[1.1] tracking-[-0.04em] text-ink sm:text-[2.5rem]">Common questions</h2>
            <div className="divide-y divide-line border-y border-line">
              {FAQ.map(([q, a], i) => (
                <details key={q} name="faq" open={i === 0} className="faq group">
                  <summary className="flex cursor-pointer list-none items-center justify-between gap-6 py-5 text-[16px] font-medium tracking-[-0.015em] text-ink [&::-webkit-details-marker]:hidden">
                    {q}
                    <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" className="h-4 w-4 shrink-0 text-ink-2 transition-transform duration-300 group-open:rotate-45">
                      <path d="M8 3v10M3 8h10" />
                    </svg>
                  </summary>
                  <p className="max-w-[60ch] pb-6 text-[14.5px] leading-[1.7] text-ink-2">{a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        {/* Closing call */}
        <section className="py-20 lg:py-24">
          <div className={cx(wrap, "flex flex-col items-start justify-between gap-8 sm:flex-row sm:items-center")}>
            <div>
              <h2 className="text-[1.75rem] font-semibold tracking-[-0.035em] text-ink sm:text-[2rem]">Start tomorrow’s list tonight</h2>
              <p className="mt-2 text-[15px] text-ink-2">Accounts are created by your admin. Ask them for an invite.</p>
            </div>
            <Link href={primary.href} className={buttonClass("primary", "lg", "h-12 px-6 text-[15px]")}>
              {primary.label}
            </Link>
          </div>
        </section>
      </main>

      <footer className="border-t border-line">
        <div className={cx(wrap, "flex flex-col gap-2 py-8 text-[13px] text-ink-3 sm:flex-row sm:items-center sm:justify-between")}>
          <span>© {new Date().getFullYear()} Tender Desk</span>
          <span>Not affiliated with GeM, CPPP or any government portal.</span>
        </div>
      </footer>
    </div>
  );
}
