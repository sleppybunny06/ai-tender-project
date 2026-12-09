import { closingLabel, type ClosingTone } from "@/lib/format";
import { STATUS_LABELS } from "@/lib/labels";
import type { TenderStatus } from "@/lib/types";
import { Badge } from "./ui";

const statusTone = { new: "slate", shortlisted: "blue", documents_received: "amber", analysed: "green", dropped: "grey" } as const;

export function StatusBadge({ status }: { status: TenderStatus }) {
  return <Badge tone={statusTone[status]}>{STATUS_LABELS[status]}</Badge>;
}

const closingTone: Record<ClosingTone, "red" | "amber" | "green" | "grey"> = {
  urgent: "red",
  soon: "amber",
  open: "green",
  closed: "grey",
  unknown: "grey",
};

export function ClosingBadge({ closingAt }: { closingAt: string | null }) {
  const { text, tone } = closingLabel(closingAt);
  return <Badge tone={closingTone[tone]}>{text}</Badge>;
}
