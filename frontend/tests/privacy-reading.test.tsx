import fs from "node:fs";
import path from "node:path";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PrivacyDocument } from "@/features/privacy/PrivacyDocument";
import { splitParagraphs } from "@/features/privacy/splitParagraphs";

const POLICY = fs.readFileSync(
  path.resolve(process.cwd(), "content", "PRIVACY.md"),
  "utf8",
);

/** The words of the Markdown in order, without its marks. */
const words = (markdown: string): string =>
  markdown
    .replace(/\r\n/g, "\n")
    .split("\n")
    .filter((line) => !/^\s*\|[\s|:-]+\|\s*$/.test(line))
    .map((line) =>
      line.replace(/^\s*(#{1,4}|-)\s+/, "").replace(/^\s*\||\|\s*$/g, ""),
    )
    .join(" ")
    .replace(/(`[^`]*`)|\|/g, (_, code) => code ?? " ")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/`|\*\*/g, "")
    .replace(/\s+/g, " ")
    .trim();

/** A sentence of `length` characters. */
const sentence = (start: string, length = 200): string =>
  `${start} ${"word ".repeat(100)}`.slice(0, length - 1).trimEnd() + ".";

describe("splitting a long block", () => {
  const rejoined = (text: string): string[] => {
    const parts = splitParagraphs(text);
    expect(parts.join(" ")).toBe(text);
    return parts;
  };

  it("leaves a short block whole", () => {
    const text = `${sentence("One")} ${sentence("Two")}`;
    expect(rejoined(text)).toEqual([text]);
  });

  it("sets whole sentences in paragraphs of about 300 to 500 characters", () => {
    const parts = rejoined(
      ["One", "Two", "Three", "Four", "Five", "Six"]
        .map((start) => sentence(start))
        .join(" "),
    );
    expect(parts).toHaveLength(3);
    for (const part of parts) {
      expect(part.length).toBeGreaterThanOrEqual(300);
      expect(part.length).toBeLessThanOrEqual(500);
      expect(part.endsWith(".")).toBe(true);
    }
  });

  it.each([
    ["code", "`first. Second`"],
    ["a link", "[first. Second](https://example.com)"],
    ["bold text", "**first. Second**"],
    ["brackets", "(first. Second)"],
    ["an abbreviation", "e.g. Second"],
  ])("never splits inside %s", (_name, piece) => {
    const long = sentence("One", 320);
    const text = `${long.slice(0, -1)} ${piece} ${sentence("Three", 300)}`;
    for (const part of rejoined(text)) {
      if (part.includes("Second")) expect(part).toContain(piece);
    }
  });

  it("starts a new paragraph at a bold label", () => {
    const parts = rejoined(
      `${sentence("One", 320)} **Label:** ${sentence("Two", 320)}`,
    );
    expect(parts).toHaveLength(2);
    expect(parts[1].startsWith("**Label:**")).toBe(true);
  });
});

describe("the statement as set", () => {
  const draw = (): HTMLElement =>
    render(<PrivacyDocument markdown={POLICY} />).container;

  it("has every word of the Markdown, in order", () => {
    const article = draw().cloneNode(true) as HTMLElement;
    // Added around the text: the contents list and the cell labels.
    article
      .querySelectorAll("nav, [data-cell-label]")
      .forEach((node) => node.remove());
    const bare = (text: string): string => text.replace(/\s+/g, "");
    expect(bare(article.textContent!)).toBe(bare(words(POLICY)));
  });

  it("puts a space wherever two paragraphs meet", () => {
    const groups = new Map<Element, string[]>();
    for (const paragraph of draw().querySelectorAll("[data-part]")) {
      const parent = paragraph.parentElement!;
      groups.set(parent, [
        ...(groups.get(parent) ?? []),
        paragraph.textContent!,
      ]);
    }
    expect(groups.size).toBeGreaterThan(2);
    const all = words(POLICY);
    for (const parts of groups.values()) {
      expect(all).toContain(parts.join(" ").replace(/\s+/g, " ").trim());
    }
  });

  it("keeps a split point one list item", () => {
    draw();
    const section = document.getElementById("7-retention-deletion")!;
    let list = section.nextElementSibling!;
    while (list.tagName !== "UL") list = list.nextElementSibling!;
    const items = within(list as HTMLElement).getAllByRole("listitem");
    expect(items.at(-1)!.querySelectorAll("p").length).toBeGreaterThan(2);
  });

  it("has one contents list, between the introduction and section 1", () => {
    draw();
    const contents = screen.getByRole("navigation", { name: "Contents" });
    const first = screen.getByRole("heading", { name: /^1\./ });
    const title = screen.getByRole("heading", { name: /Governance Statement/ });
    const after = Node.DOCUMENT_POSITION_FOLLOWING;
    expect(title.compareDocumentPosition(contents) & after).toBeTruthy();
    expect(contents.compareDocumentPosition(first) & after).toBeTruthy();
    expect(screen.getAllByRole("navigation")).toHaveLength(1);
  });
});
