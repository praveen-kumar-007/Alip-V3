import type { ReactNode } from "react";

/** True when the corrected name adds something to the words as written (they do not already contain it). */
export function differs(canonical: string | null | undefined, written: string | null | undefined): canonical is string {
  if (!canonical || !written) return false;
  const bare = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  return !bare(written).includes(bare(canonical));
}

/**
 * A value with its corrected name (D-37): the canonical name of the person, place, bank, court, office or company,
 * and below it the words as the page wrote them, which stay the proof. When the two agree, only the words are shown.
 */
export function Corrected({ canonical, written, fallback }: { canonical: string | null | undefined; written: string | null | undefined; fallback?: ReactNode }) {
  if (!differs(canonical, written)) return <>{fallback ?? written}</>;
  return (
    <>
      <span title="The corrected name: the same person, place or body as the words below">{canonical}</span>
      <span className="cell-sub">written as “{written}”</span>
    </>
  );
}
