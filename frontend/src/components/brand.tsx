import Link from "next/link";
import { cx } from "./ui";

export function LogoMark() {
  return (
    <span aria-hidden className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-ink text-white">
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
        <path d="M9.5 1.75H4.25a1 1 0 0 0-1 1v10.5a1 1 0 0 0 1 1h7.5a1 1 0 0 0 1-1V4.75z" />
        <path d="M9.5 1.75v3h3M5.75 8.5h4.5M5.75 11h3" />
      </svg>
    </span>
  );
}

export function Logo({ href }: { href?: string }) {
  const inner = (
    <>
      <LogoMark />
      <span className="text-[15px] font-semibold tracking-[-0.02em] text-ink">Tender Desk</span>
    </>
  );
  return href ? (
    <Link href={href} className="inline-flex items-center gap-2 rounded-md">
      {inner}
    </Link>
  ) : (
    <span className="inline-flex items-center gap-2">{inner}</span>
  );
}

export function Footer() {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto flex w-full max-w-[1200px] flex-col gap-2 px-6 py-8 text-[13px] text-ink-3 sm:flex-row sm:items-center sm:justify-between">
        <span>© {new Date().getFullYear()} Tender Desk · Government tenders for the team</span>
        <span>Portals crawled daily at 7:00 am and 4:00 pm</span>
      </div>
    </footer>
  );
}

// Decorative network of nodes for the sign-in hero. Pure SVG and CSS; it stops moving when the
// visitor asks for reduced motion.
type Node = { x: number; y: number; r: number; tone: "indigo" | "soft" | "green"; halo?: number };
const NODES: Node[] = [
  { x: 70, y: 96, r: 3, tone: "soft" },
  { x: 168, y: 128, r: 5, tone: "indigo" },
  { x: 96, y: 250, r: 5, tone: "indigo", halo: 34 },
  { x: 300, y: 58, r: 3, tone: "soft" },
  { x: 268, y: 186, r: 4, tone: "indigo" },
  { x: 430, y: 132, r: 5, tone: "indigo" },
  { x: 396, y: 306, r: 3, tone: "soft" },
  { x: 566, y: 198, r: 6, tone: "indigo", halo: 46 },
  { x: 612, y: 112, r: 6, tone: "green" },
  { x: 530, y: 290, r: 4, tone: "indigo" },
  { x: 742, y: 176, r: 4, tone: "green" },
  { x: 700, y: 336, r: 3, tone: "soft" },
  { x: 832, y: 92, r: 4, tone: "indigo" },
  { x: 892, y: 268, r: 4, tone: "indigo" },
  { x: 972, y: 138, r: 5, tone: "indigo", halo: 38 },
  { x: 1086, y: 70, r: 3, tone: "soft" },
  { x: 1118, y: 252, r: 3, tone: "soft" },
  { x: 1000, y: 340, r: 3, tone: "soft" },
];
const EDGES: [number, number][] = [
  [0, 1], [1, 2], [1, 4], [3, 5], [4, 5], [4, 6], [5, 7], [5, 8], [7, 8], [7, 9], [9, 11],
  [8, 10], [10, 12], [10, 13], [12, 14], [13, 14], [14, 15], [14, 16], [13, 17],
];
const FILL = { indigo: "#6366f1", soft: "#a5b4fc", green: "#22c55e" } as const;

export function Constellation({ className }: { className?: string }) {
  return (
    <div aria-hidden className={cx("pointer-events-none", className)}>
      <div className="absolute inset-0 bg-[radial-gradient(48%_70%_at_50%_30%,rgba(99,102,241,0.08),transparent_72%)]" />
      <svg
        viewBox="0 0 1200 420"
        preserveAspectRatio="xMidYMid slice"
        className="absolute inset-0 h-full w-full [mask-image:radial-gradient(ellipse_75%_80%_at_50%_40%,#000_45%,transparent_100%)]"
      >
        <g stroke="#6366f1" strokeOpacity="0.14" strokeWidth="1">
          {EDGES.map(([a, b]) => (
            <line key={`${a}-${b}`} x1={NODES[a].x} y1={NODES[a].y} x2={NODES[b].x} y2={NODES[b].y} />
          ))}
        </g>
        {NODES.map((n, i) =>
          n.halo ? (
            <circle
              key={`h${i}`}
              cx={n.x}
              cy={n.y}
              r={n.halo}
              fill="none"
              stroke="#6366f1"
              strokeOpacity="0.16"
              className="animate-halo [transform-box:fill-box] [transform-origin:center]"
              style={{ animationDelay: `${i * -0.9}s` }}
            />
          ) : null,
        )}
        {NODES.map((n, i) => (
          <circle
            key={i}
            cx={n.x}
            cy={n.y}
            r={n.r}
            fill={FILL[n.tone]}
            fillOpacity={n.tone === "soft" ? 0.7 : 0.75}
            className="animate-node"
            style={{ animationDelay: `${(i % 6) * -0.8}s` }}
          />
        ))}
      </svg>
    </div>
  );
}
