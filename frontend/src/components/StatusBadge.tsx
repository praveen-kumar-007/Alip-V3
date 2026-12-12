import type { Tone } from "./ui";

/** The nine statuses of the board. Colour is an addition to the word, never a replacement for it. */
const TONES: Record<string, Tone> = {
  PRESENT: "ok",
  PARTIAL: "warn",
  LATE: "warn",
  MISSING: "bad",
  ERROR: "bad",
  NA: "neutral",
  MISFILED: "violet",
  NOT_REPEATED: "info",
  COPY_ONLY: "info",
};

export const TO_DECIDE = "to decide";

export function statusTone(status: string | null | undefined): Tone {
  if (!status) return "pending";
  return TONES[status] ?? "neutral";
}

/** The word shown for a status. A cell with no status is "to decide"; it is never called MISSING. */
export function statusLabel(status: string | null | undefined): string {
  return status ? status.replace(/_/g, " ") : TO_DECIDE;
}

export function StatusBadge({ status }: { status: string | null | undefined }) {
  return (
    <span className={`badge badge-${statusTone(status)}`} data-status={status ?? "undecided"}>
      {statusLabel(status)}
    </span>
  );
}

// ---- other vocabularies of the API, each shown as its own words plus a tone ----
const SUPPLY: Record<string, Tone> = {
  SUPPLIED: "ok",
  "PARTLY SUPPLIED": "warn",
  PROBABLE: "info",
  "NOT SUPPLIED": "bad",
  "NOT YET TALLIED": "pending",
};

export function supplyTone(position: string): Tone {
  return SUPPLY[position] ?? "neutral";
}

const JOB: Record<string, Tone> = { queued: "pending", running: "info", waiting_review: "warn", done: "ok", failed: "bad", cancelled: "neutral" };

export function jobTone(status: string): Tone {
  return JOB[status] ?? "neutral";
}

export function severityTone(severity: string): Tone {
  const s = severity.toUpperCase();
  if (s.startsWith("HIGH")) return "bad";
  if (s.startsWith("REVIEW") || s.startsWith("NORMAL")) return "warn";
  return "neutral";
}

export function copyTone(kind: string | null | undefined): Tone {
  if (kind === "original") return "ok";
  if (kind === "xerox") return "info";
  return "pending";
}
