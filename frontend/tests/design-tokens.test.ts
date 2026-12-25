import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const css = readFileSync(resolve("src/app/globals.css"), "utf8");
const root = css.slice(css.indexOf(":root {"), css.indexOf("}"));
const tokens = new Map(
  Array.from(root.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6});/gi), (match) => [
    match[1],
    match[2],
  ]),
);
tokens.set("white", "#ffffff");

function luminance(name: string): number {
  const hex = tokens.get(name);
  if (!hex) throw new Error(`unknown token --${name}`);
  const [r, g, b] = [1, 3, 5].map((start) => {
    const channel = parseInt(hex.slice(start, start + 2), 16) / 255;
    return channel <= 0.04045
      ? channel / 12.92
      : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [low, high] = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (high + 0.05) / (low + 0.05);
}

const PAGE = ["background", "surface"];
const SURFACES = [
  ...PAGE,
  "surface-subtle",
  "primary-soft",
  "success-soft",
  "warning-soft",
  "danger-soft",
];

function pairs(fronts: string[], backs: string[]): [string, string][] {
  return fronts.flatMap((front) =>
    backs.map((back): [string, string] => [front, back]),
  );
}

describe("design tokens", () => {
  it.each([
    ...pairs(
      [
        "foreground",
        "muted",
        "primary",
        "success-text",
        "warning-text",
        "danger-text",
      ],
      SURFACES,
    ),
    ...pairs(["white"], ["primary", "primary-hover"]),
  ])("text --%s on --%s reaches 4.5:1", (front, back) => {
    expect(contrast(front, back)).toBeGreaterThanOrEqual(4.5);
  });

  it.each([
    ...pairs(["control-border"], SURFACES),
    ...pairs(["primary", "success", "warning", "danger"], PAGE),
    ...pairs(
      ["chart-1", "chart-2", "chart-2-strong", "primary-hover"],
      [...PAGE, "surface-subtle"],
    ),
  ])("shape --%s on --%s reaches 3:1", (front, back) => {
    expect(contrast(front, back)).toBeGreaterThanOrEqual(3);
  });
});
