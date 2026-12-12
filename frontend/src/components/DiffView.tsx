import { useMemo, type ReactNode } from "react";

export interface DiffToken {
  text: string;
  changed: boolean;
}

/** Words and the white space between them, kept so the text reads exactly as it was returned. */
function tokens(s: string): string[] {
  return s.split(/(\s+)/).filter((t) => t !== "");
}

const LIMIT = 4_000_000;

/**
 * Word-level comparison of two texts (longest common subsequence). Words that are in one text and not
 * the other are marked. Past a size limit nothing is marked, and the caller is told so.
 */
export function diffWords(left: string, right: string): { left: DiffToken[]; right: DiffToken[]; compared: boolean } {
  const a = tokens(left);
  const b = tokens(right);
  if (a.length * b.length > LIMIT) {
    return { left: a.map((t) => ({ text: t, changed: false })), right: b.map((t) => ({ text: t, changed: false })), compared: false };
  }
  const w = b.length + 1;
  const table = new Uint32Array((a.length + 1) * w);
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i * w + j] = a[i] === b[j] ? table[(i + 1) * w + j + 1]! + 1 : Math.max(table[(i + 1) * w + j]!, table[i * w + j + 1]!);
    }
  }
  const outA: DiffToken[] = [];
  const outB: DiffToken[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      outA.push({ text: a[i]!, changed: false });
      outB.push({ text: b[j]!, changed: false });
      i++;
      j++;
    } else if (table[(i + 1) * w + j]! >= table[i * w + j + 1]!) {
      outA.push({ text: a[i]!, changed: a[i]!.trim() !== "" });
      i++;
    } else {
      outB.push({ text: b[j]!, changed: b[j]!.trim() !== "" });
      j++;
    }
  }
  for (; i < a.length; i++) outA.push({ text: a[i]!, changed: a[i]!.trim() !== "" });
  for (; j < b.length; j++) outB.push({ text: b[j]!, changed: b[j]!.trim() !== "" });
  return { left: outA, right: outB, compared: true };
}

function render(list: DiffToken[]): ReactNode {
  return list.map((t, n) =>
    t.changed ? (
      <mark key={n} className="diff-mark">
        {t.text}
      </mark>
    ) : (
      <span key={n}>{t.text}</span>
    ),
  );
}

/** Two texts side by side with the differing words marked (and underlined, not by colour alone). */
export function DiffView({
  leftLabel,
  rightLabel,
  left,
  right,
  leftMeta,
  rightMeta,
}: {
  leftLabel: string;
  rightLabel: string;
  left: string | null;
  right: string | null;
  leftMeta?: ReactNode;
  rightMeta?: ReactNode;
}) {
  const diff = useMemo(() => diffWords(left ?? "", right ?? ""), [left, right]);
  return (
    <div className="diff">
      <div className="diff-col">
        <h4>{leftLabel}</h4>
        {leftMeta}
        {left ? <pre className="paper-text">{render(diff.left)}</pre> : <p className="muted">no text returned</p>}
      </div>
      <div className="diff-col">
        <h4>{rightLabel}</h4>
        {rightMeta}
        {right ? <pre className="paper-text">{render(diff.right)}</pre> : <p className="muted">no text returned</p>}
      </div>
      {!diff.compared && <p className="hint diff-note">The texts are too long to compare word by word; differences are not marked.</p>}
      {diff.compared && left && right && (
        <p className="hint diff-note">Words that differ between the two are marked and underlined.</p>
      )}
    </div>
  );
}
