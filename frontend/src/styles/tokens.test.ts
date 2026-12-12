/**
 * Measures the contrast of the colour pairs the design system uses for text, straight from tokens.css,
 * with the WCAG 2 formula. Normal text needs 4.5:1 (AA); the edge of a control needs 3:1.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(__dirname, "tokens.css"), "utf8");

function token(name: string): string {
  const m = new RegExp(`--${name}:\\s*([^;]+);`).exec(css);
  if (!m?.[1]) throw new Error(`token --${name} is not defined`);
  const value = m[1].trim();
  const ref = /^var\(--([a-z0-9-]+)\)$/.exec(value);
  return ref?.[1] ? token(ref[1]) : value;
}

function luminance(hex: string): number {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m?.[1]) throw new Error(`not a six-digit colour: ${hex}`);
  const channels = [0, 2, 4].map((i) => parseInt(m[1]!.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * channels[0]! + 0.7152 * channels[1]! + 0.0722 * channels[2]!;
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

const TEXT_PAIRS: [string, string][] = [
  ["text", "bg"],
  ["text", "surface"],
  ["text", "surface-2"],
  ["text-muted", "bg"],
  ["text-muted", "surface"],
  ["text-muted", "surface-2"],
  ["link", "bg"],
  ["link", "surface"],
  ["on-navy", "navy"],
  ["on-navy-muted", "navy"],
  ["on-navy", "navy-3"],
  ["on-navy-muted", "navy-2"],
  ["white", "primary"],
  ["white", "primary-hover"],
  ["white", "danger"],
  ["white", "ink"],
  ["ok-fg", "ok-bg"],
  ["warn-fg", "warn-bg"],
  ["bad-fg", "bad-bg"],
  ["info-fg", "info-bg"],
  ["violet-fg", "violet-bg"],
  ["ai-fg", "ai-bg"],
  ["neutral-fg", "neutral-bg"],
  ["pending-fg", "pending-bg"],
  ["info-fg", "selected-bg"],
  ["text", "selected-bg"],
  ["mark-fg", "mark-bg"],
  ["text", "paper-bg"],
];

describe("design tokens", () => {
  // The palette was renewed at the user's request of 7 December 2026 ("make it professional ... premium UI"): a quiet light
  // canvas, white surfaces and one blue accent (the token keeps its old name "teal" so every rule that uses it follows).
  it("the palette is defined exactly", () => {
    const want = { ink: "#1d1d1f", navy: "#182b3a", canvas: "#f5f5f7", white: "#ffffff", slate: "#6e6e73", line: "#e3e3e8", teal: "#0066cc", brass: "#a8874a", red: "#c4314b", amber: "#c7791b", green: "#248a3d" };
    for (const [name, hex] of Object.entries(want)) expect(token(name)).toBe(hex);
  });

  it.each(TEXT_PAIRS)("text %s on %s is at least 4.5:1", (fg, bg) => {
    expect(contrast(token(fg), token(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it("the focus ring and the edge of a control are at least 3:1 against what is behind them", () => {
    expect(contrast(token("focus"), token("surface"))).toBeGreaterThanOrEqual(3);
    expect(contrast(token("focus"), token("bg"))).toBeGreaterThanOrEqual(3);
    expect(contrast(token("focus-on-dark"), token("navy"))).toBeGreaterThanOrEqual(3);
    expect(contrast(token("pending-bd"), token("surface"))).toBeGreaterThanOrEqual(3);
  });
});
