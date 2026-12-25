import type { ReactNode } from "react";
import { ScrollableTableRegion } from "@/shared/components/ui/ScrollableTableRegion";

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

function renderInline(text: string, inTable = false): ReactNode[] {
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
          className={
            inTable
              ? "rounded bg-[var(--background)] px-1 py-0.5 font-mono text-[0.9em] break-normal"
              : "rounded bg-[var(--background)] px-1 py-0.5 font-mono text-[0.9em] break-words [overflow-wrap:anywhere]"
          }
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
  const sections: { id: string; title: string }[] = [];
  let contentsIndex = -1;

  const flushBullets = (): void => {
    if (bullets.length === 0) return;
    blocks.push(
      <ul
        key={`ul-${blocks.length}`}
        className="max-w-[72ch] list-disc space-y-2 pl-6 leading-relaxed"
      >
        {bullets.map((item, index) => (
          <li key={index}>{renderInline(item)}</li>
        ))}
      </ul>,
    );
    bullets = [];
  };

  const flushParagraph = (): void => {
    if (paragraph.length === 0) return;
    blocks.push(
      <p key={`p-${blocks.length}`} className="max-w-[72ch] leading-relaxed">
        {renderInline(paragraph.join(" "))}
      </p>,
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
        if (contentsIndex < 0) contentsIndex = blocks.length;
        sections.push({ id, title: lastHeading });
      }
      if (level <= 2) {
        blocks.push(
          <h2
            key={`h-${blocks.length}`}
            id={id}
            tabIndex={-1}
            className="mt-6 scroll-mt-4 text-base font-semibold"
          >
            {renderInline(headingText)}
          </h2>,
        );
      } else {
        blocks.push(
          <h3
            key={`h-${blocks.length}`}
            id={id}
            tabIndex={-1}
            className="mt-4 scroll-mt-4 text-base font-semibold"
          >
            {renderInline(headingText)}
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
        >
          {/* In a container too narrow for the 44rem table each row stacks;
              explicit roles keep it a table. */}
          <table
            role="table"
            className="w-full border-collapse text-left text-sm [@container(max-width:767.9px)]:block [@container(min-width:768px)]:min-w-[44rem]"
          >
            <thead
              role="rowgroup"
              className="[@container(max-width:767.9px)]:sr-only"
            >
              <tr
                role="row"
                className="border-b border-[var(--border)] bg-[var(--background)]"
              >
                {headers.map((cell, cellIndex) => (
                  <th
                    key={cellIndex}
                    role="columnheader"
                    scope="col"
                    className={`px-3 py-2 align-top font-semibold ${cellIndex <= 1 ? "whitespace-nowrap" : ""}`}
                  >
                    {renderInline(cell, true)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody
              role="rowgroup"
              className="[@container(max-width:767.9px)]:block"
            >
              {rows.map((row, rIndex) => (
                <tr
                  key={rIndex}
                  role="row"
                  className="border-b border-[var(--border)] last:border-b-0 [@container(max-width:767.9px)]:block [@container(max-width:767.9px)]:py-2"
                >
                  {headers.map((header, cellIndex) => (
                    <td
                      key={cellIndex}
                      role="cell"
                      className={`px-3 py-2 align-top leading-relaxed [@container(max-width:767.9px)]:block [@container(max-width:767.9px)]:py-1 [@container(max-width:767.9px)]:[overflow-wrap:anywhere] [@container(max-width:767.9px)]:[&_code]:[overflow-wrap:anywhere] ${cellIndex <= 1 ? "[@container(min-width:768px)]:whitespace-nowrap" : ""}`}
                    >
                      {/* The column header already names the cell for screen readers. */}
                      <span
                        aria-hidden="true"
                        className="block text-xs font-semibold [@container(min-width:768px)]:hidden"
                      >
                        {renderInline(header, true)}
                      </span>
                      {renderInline(row[cellIndex] ?? "", true)}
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

  if (sections.length > 1) {
    blocks.splice(
      contentsIndex,
      0,
      <nav key="contents" aria-label="Contents">
        <p className="font-semibold">Contents</p>
        <ul className="mt-1">
          {sections.map((section) => (
            <li key={section.id}>
              <a
                href={`#${section.id}`}
                className="inline-block py-1 text-[var(--primary)] underline underline-offset-2"
              >
                {section.title}
              </a>
            </li>
          ))}
        </ul>
      </nav>,
    );
  }

  return <div className="min-w-0 space-y-3 text-sm sm:text-base">{blocks}</div>;
}
