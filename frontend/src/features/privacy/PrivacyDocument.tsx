import type { ReactNode } from "react";
import { ScrollableTableRegion } from "@/shared/components/ui/ScrollableTableRegion";
import { ReadingColumns } from "./ReadingColumns";
import { splitParagraphs } from "./splitParagraphs";

const INLINE_TOKEN_RE = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g;
const TABLE_SEPARATOR_RE = /^\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?$/;

const CONTROL_CHAR_RE = /[\u0000-\u001f\u007f]/;

function safeHref(raw: string): { href: string; external: boolean } | null {
  const trimmed = raw.trim();
  if (!trimmed || CONTROL_CHAR_RE.test(trimmed)) {
    return null;
  }
  if (trimmed.startsWith("#")) {
    return { href: trimmed, external: false };
  }
  if (trimmed.startsWith("/")) {
    if (trimmed.startsWith("//") || trimmed.includes("\\")) {
      return null;
    }
    try {
      const resolved = new URL(trimmed, "https://local.invalid");
      if (resolved.origin !== "https://local.invalid") return null;
      return {
        href: `${resolved.pathname}${resolved.search}${resolved.hash}`,
        external: false,
      };
    } catch {
      return null;
    }
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return { href: parsed.href, external: true };
    }
  } catch {
    return null;
  }
  return null;
}

function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const regex = new RegExp(INLINE_TOKEN_RE.source, "g");
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      nodes.push(
        <code
          key={`code-${match.index}`}
          className="rounded bg-[var(--background)] box-decoration-clone px-1 py-0.5 font-mono text-[0.85em] [overflow-wrap:anywhere]"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("**") && token.endsWith("**")) {
      nodes.push(
        <strong key={`strong-${match.index}`}>{token.slice(2, -2)}</strong>,
      );
    } else {
      const linkMatch = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token);
      if (linkMatch) {
        const [, label, rawUrl] = linkMatch;
        const safe = safeHref(rawUrl);
        if (safe) {
          nodes.push(
            <a
              key={`link-${match.index}`}
              href={safe.href}
              rel={safe.external ? "noopener noreferrer" : undefined}
              className="text-[var(--primary)] underline underline-offset-2"
            >
              {label}
            </a>,
          );
        } else {
          nodes.push(label);
        }
      } else {
        nodes.push(token);
      }
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function parseTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

/** Heading or link text without Markdown delimiters. */
function plainText(text: string): string {
  return text.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/`|\*\*/g, "");
}

/** A long block as paragraphs of its own sentences, a short one as it is. */
function renderBlock(text: string): ReactNode {
  const parts = splitParagraphs(text);
  if (parts.length === 1) return renderInline(text);
  return parts.map((part, index) => (
    <p key={index} data-part className={index > 0 ? "mt-2" : undefined}>
      {renderInline(part)}
    </p>
  ));
}

/** A heading breaks between words, not at the hyphen inside one. */
function renderHeading(text: string): ReactNode {
  return text.split(/(\S+-\S+)/).map((piece, index) =>
    index % 2 ? (
      <span key={index} className="whitespace-nowrap">
        {piece}
      </span>
    ) : (
      renderInline(piece)
    ),
  );
}

/** Minimal safe Markdown renderer for the committed privacy statement. */
export function PrivacyDocument({
  markdown,
}: {
  markdown: string;
}): React.JSX.Element {
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];
  let paragraph: string[] = [];
  let lastHeading = "Privacy table";
  const idCounts = new Map<string, number>();
  const sections: { id: string; label: string }[] = [];
  const starts: number[] = [];

  const flushBullets = (): void => {
    if (bullets.length === 0) return;
    blocks.push(
      <ul key={`ul-${blocks.length}`} className="list-disc space-y-3 pl-6">
        {bullets.map((item, index) => (
          <li key={index}>{renderBlock(item)}</li>
        ))}
      </ul>,
    );
    bullets = [];
  };

  const flushParagraph = (): void => {
    if (paragraph.length === 0) return;
    const text = paragraph.join(" ");
    const Tag = splitParagraphs(text).length > 1 ? "div" : "p";
    blocks.push(
      <Tag key={`p-${blocks.length}`} className="text-pretty">
        {renderBlock(text)}
      </Tag>,
    );
    paragraph = [];
  };

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i].trim();
    if (line.length === 0) {
      flushBullets();
      flushParagraph();
      continue;
    }

    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    if (heading) {
      flushBullets();
      flushParagraph();
      const level = heading[1].length;
      const headingText = heading[2].trim();
      lastHeading = plainText(headingText);
      const slug = lastHeading
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "");
      const seen = (idCounts.get(slug) ?? 0) + 1;
      idCounts.set(slug, seen);
      const id = seen > 1 ? `${slug}-${seen}` : slug;
      if (level === 2) {
        starts.push(blocks.length);
        sections.push({ id, label: lastHeading });
      }
      if (level === 1) {
        blocks.push(
          <h2
            key={`h-${blocks.length}`}
            id={id}
            tabIndex={-1}
            className="scroll-mt-4 text-2xl font-bold text-balance sm:text-[1.4375rem]"
          >
            {renderHeading(headingText)}
          </h2>,
        );
      } else if (level === 2) {
        blocks.push(
          <h2
            key={`h-${blocks.length}`}
            id={id}
            tabIndex={-1}
            className="scroll-mt-4 text-[1.375rem] leading-snug font-bold text-balance sm:text-[1.3125rem]"
          >
            {renderHeading(headingText)}
          </h2>,
        );
      } else {
        blocks.push(
          <h3
            key={`h-${blocks.length}`}
            id={id}
            tabIndex={-1}
            className="mt-6 scroll-mt-4 text-lg font-semibold text-balance sm:text-[1.1875rem]"
          >
            {renderHeading(headingText)}
          </h3>,
        );
      }
      continue;
    }

    const nextLine = i + 1 < lines.length ? lines[i + 1].trim() : "";
    if (line.includes("|") && TABLE_SEPARATOR_RE.test(nextLine)) {
      flushBullets();
      flushParagraph();
      const headers = parseTableRow(line);
      const rows: string[][] = [];
      let rowIndex = i + 2;
      while (rowIndex < lines.length) {
        const candidate = lines[rowIndex].trim();
        if (!candidate || !candidate.includes("|")) break;
        rows.push(parseTableRow(candidate));
        rowIndex += 1;
      }
      blocks.push(
        <ScrollableTableRegion
          key={`table-${blocks.length}`}
          label={lastHeading}
          hint="Scroll horizontally to view all consent details."
          framed={false}
        >
          {/* One block per row at every width: the two long columns need
              the full measure. Explicit roles keep it a table. */}
          <table role="table" className="block w-full text-left">
            <thead role="rowgroup" className="sr-only">
              <tr role="row">
                {headers.map((cell, cellIndex) => (
                  <th
                    key={cellIndex}
                    role="columnheader"
                    scope="col"
                    className="font-semibold"
                  >
                    {renderInline(cell)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody role="rowgroup" className="block space-y-4">
              {rows.map((row, rIndex) => (
                <tr
                  key={rIndex}
                  role="row"
                  className="grid grid-cols-[minmax(0,1fr)_auto] overflow-hidden rounded-lg border border-[var(--border)] pb-4"
                >
                  {headers.map((header, cellIndex) => (
                    <td
                      key={cellIndex}
                      role="cell"
                      className={`min-w-0 px-4 [overflow-wrap:anywhere] ${
                        cellIndex === 0
                          ? "col-start-2 row-start-1 flex items-center justify-end gap-1 border-b border-[var(--border)] bg-[var(--background)] py-2"
                          : cellIndex === 1
                            ? "col-start-1 row-start-1 flex items-center border-b border-[var(--border)] bg-[var(--background)] py-2 font-semibold"
                            : "col-span-2 pt-4"
                      }`}
                    >
                      {/* The column header already names the cell for screen readers. */}
                      <span
                        aria-hidden="true"
                        data-cell-label
                        className={
                          cellIndex === 0
                            ? "muted"
                            : cellIndex === 1
                              ? "hidden"
                              : "block text-base font-semibold"
                        }
                      >
                        {renderInline(header)}
                      </span>
                      {cellIndex === 0 ? " " : null}
                      {/* The head strip is one line; the other cells hold text. */}
                      {cellIndex <= 1 ? (
                        <span>{renderInline(row[cellIndex] ?? "")}</span>
                      ) : (
                        <div>{renderBlock(row[cellIndex] ?? "")}</div>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollableTableRegion>,
      );
      i = rowIndex - 1;
      continue;
    }

    if (line.startsWith("- ")) {
      flushParagraph();
      bullets.push(line.slice(2).trim());
      continue;
    }

    if (bullets.length > 0) {
      bullets[bullets.length - 1] = `${bullets[bullets.length - 1]} ${line}`;
      continue;
    }

    paragraph.push(line);
  }
  flushBullets();
  flushParagraph();

  const flow = "mx-auto min-w-0 max-w-[42rem] space-y-3";
  if (sections.length < 2) {
    return (
      <div className={`${flow} text-base sm:text-[1.0625rem]`}>{blocks}</div>
    );
  }
  // One contents list, between the introduction and the sections.
  return (
    <ReadingColumns
      items={sections}
      introduction={blocks.slice(0, starts[0])}
      sections={starts.map((start, index) => (
        <section
          key={sections[index].id}
          className="space-y-3 border-t border-[var(--border)] pt-8"
        >
          {blocks.slice(start, starts[index + 1])}
        </section>
      ))}
    />
  );
}
