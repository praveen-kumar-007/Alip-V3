/** Small pure helpers. Nothing here invents a value: a null stays "not stated". */

export const NOT_STATED = "not stated";
export const PAGE_NOT_RECORDED = "page not recorded";

/** The citation form used everywhere: (file name, p. N). N is always the FILE page. */
export function citation(fileName: string | null | undefined, filePage: number | null | undefined): string {
  const name = fileName && fileName.trim() ? fileName : "file name not recorded";
  return filePage == null ? `(${name}, ${PAGE_NOT_RECORDED})` : `(${name}, p. ${filePage})`;
}

export function pageRange(start: number | null | undefined, end: number | null | undefined): string {
  if (start == null) return PAGE_NOT_RECORDED;
  return end == null || end === start ? `file p. ${start}` : `file pp. ${start}-${end}`;
}

export function pagePath(caseId: number, bookId: number, filePage: number): string {
  return `/cases/${caseId}/books/${bookId}/pages/${filePage}`;
}

export function shortHash(sha: string): string {
  return sha.length > 16 ? `${sha.slice(0, 8)}…${sha.slice(-6)}` : sha;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return NOT_STATED;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : value;
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return NOT_STATED;
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(value);
  return m ? `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}${m[6] ? `:${m[6]}` : ""}` : value;
}

export function formatBytes(n: number | null | undefined): string {
  if (n == null) return NOT_STATED;
  if (n < 1024) return `${n} bytes`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function text(value: string | number | null | undefined): string {
  return value === null || value === undefined || value === "" ? NOT_STATED : String(value);
}

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** "x,y,w,h" as fractions of the page. Anything else gives null: no box is drawn rather than a guessed one. */
export function parseBox(wordBox: string | null | undefined): Box | null {
  if (!wordBox) return null;
  const parts = wordBox.split(",").map((p) => Number(p.trim()));
  if (parts.length !== 4 || parts.some((n) => !Number.isFinite(n) || n < 0 || n > 1)) return null;
  const [x, y, w, h] = parts as [number, number, number, number];
  if (w <= 0 || h <= 0) return null;
  return { x, y, w: Math.min(w, 1 - x), h: Math.min(h, 1 - y) };
}

export function copyKindLabel(kind: string | null | undefined): string {
  if (kind === "original") return "original";
  if (kind === "xerox") return "xerox";
  if (kind === "unknown") return "unknown";
  return NOT_STATED;
}

export function roleAtLeast(role: string | undefined, minimum: "reader" | "reviewer" | "administrator"): boolean {
  const order = ["reader", "reviewer", "administrator"];
  return role !== undefined && order.indexOf(role) >= order.indexOf(minimum);
}

/** A person's name, or the rule that suggested the row, said plainly. */
export function who(value: string | null | undefined, none = "nobody yet"): string {
  if (!value) return none;
  if (value.startsWith("rule:")) return `rule “${value.slice(5)}”`;
  if (value.startsWith("llm:")) return `language model (${value.slice(4)})`;
  return value;
}

export type SourceKind = "rule" | "model" | "person";

/** Who or what wrote a row: an exact rule ("rule:<name>"), the language model ("llm:<model>") or a named person. */
export function sourceOf(value: string | null | undefined): { kind: SourceKind; detail: string } | null {
  if (!value) return null;
  if (value.startsWith("rule:")) return { kind: "rule", detail: value.slice(5) };
  if (value.startsWith("llm:")) return { kind: "model", detail: value.slice(4) };
  return { kind: "person", detail: value };
}

export function humanise(code: string): string {
  return code.replace(/_/g, " ");
}

/** Short forms that should keep their capitals when a database field name is shown as a column heading. */
const UPPER = new Set(["fir", "io", "ps", "id", "cd", "dob", "pan", "ipc", "bns", "crpc", "bnss", "cs", "ocr", "sha256"]);

/** A fixed word of the system such as SENT_UP is shown without the underscore; anything else is left exactly as it is. */
export function codeWord(value: string): string {
  return /^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$/.test(value) ? value.replace(/_/g, " ") : value;
}

/** A database name as a heading: "father_name" → "Father name", "fir_no" → "FIR no.", "is_minor" → "Minor". */
export function fieldLabel(name: string): string {
  const words = name.replace(/^is_/, "").split("_").filter(Boolean);
  const out = words.map((w) => (UPPER.has(w) ? w.toUpperCase() : w === "no" ? "no." : w)).join(" ");
  return out ? out.charAt(0).toUpperCase() + out.slice(1) : name;
}

/** The first letters of a name, for the round badge in the user menu. */
export function initials(name: string | null | undefined): string {
  const parts = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return (parts[0]!.charAt(0) + (parts.length > 1 ? parts[parts.length - 1]!.charAt(0) : "")).toUpperCase();
}

/** Today's date in words, for the dashboard heading. */
export function longDate(d: Date): string {
  return d.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
}
