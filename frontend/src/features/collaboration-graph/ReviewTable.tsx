"use client";

import { useLayoutEffect, useRef, useState } from "react";
import type { CollaborationEdge, CollaborationNode } from "@/shared/api/types";
import { Panel } from "@/shared/components/ui/Panel";
import { distinctLabels } from "./model";

// Darker for more reviews, relative to the largest number in the table.
const TONES = [
  "bg-[color-mix(in_srgb,var(--primary)_14%,var(--surface))]",
  "bg-[color-mix(in_srgb,var(--primary)_32%,var(--surface))]",
  "bg-[var(--primary)] font-semibold text-white",
];

const ROW_HEAD =
  "sticky left-0 bg-[var(--surface)] py-2 pr-2 text-left font-mono text-xs font-semibold";

/** Between the cells, in pixels: `border-spacing-1`. */
const GAP = 4;
/** The narrowest reviewer column, and the authors' for "Reviewer →". */
const CELL = 28;
const CORNER = 80;

/**
 * What the width of the box allows: whether the table has more than it shows,
 * and whether every reviewer's name fits level in its column.
 */
function useTableFit(columns: number): {
  ref: React.RefObject<HTMLDivElement>;
  overflows: boolean;
  level: boolean;
  /** The authors' column, as wide as its names need; 0 until measured. */
  authors: number;
} {
  const ref = useRef<HTMLDivElement>(null);
  const [overflows, setOverflows] = useState(false);
  const [level, setLevel] = useState(false);
  const [authors, setAuthors] = useState(0);
  // Before the first paint, so that the names are not seen to turn.
  useLayoutEffect(() => {
    const box = ref.current;
    if (!box || typeof ResizeObserver === "undefined") return;
    const fit = (): void => {
      const names = box.querySelectorAll("thead [data-name]");
      // The names set this column; `pr-2` follows them.
      const widest = Math.ceil(
        Math.max(
          CORNER,
          ...Array.from(
            box.querySelectorAll("tbody [data-name]"),
            (name) => name.getBoundingClientRect().width + 2 * GAP,
          ),
        ),
      );
      // A name is longer than it is high, whichever way it stands.
      const longest = Math.max(
        ...Array.from(names, (name) => {
          const { width, height } = name.getBoundingClientRect();
          return Math.max(width, height);
        }),
      );
      // Worked out from the box, not from the columns as they stand now, so
      // that the answer is the same in both states.
      const column = (box.clientWidth - widest - GAP * (columns + 2)) / columns;
      setAuthors(widest);
      setLevel(longest + 2 * GAP <= column);
      setOverflows(box.scrollWidth > box.clientWidth);
    };
    fit();
    const observer = new ResizeObserver(fit);
    // The table too: it can grow while its box stays the same.
    for (const element of [box, ...box.children]) observer.observe(element);
    return () => observer.disconnect();
  }, [columns]);
  return { ref, overflows, level, authors };
}

/** Whether the table needs more than half of a two-column page. */
export function needsFullWidth(members: CollaborationNode[]): boolean {
  const longest = Math.max(0, ...members.map((member) => member.label.length));
  // About 7 px per character of a name, 32 px per column.
  return Math.min(40, longest) * 7.2 + members.length * 32 > 440;
}

/**
 * Review counts with pull request authors as rows and reviewers as columns,
 * both in the order given. No sums: nothing here compares people.
 */
export function ReviewTable({
  members,
  edges,
}: {
  members: CollaborationNode[];
  edges: CollaborationEdge[];
}): React.JSX.Element {
  const counts = new Map<string, number>();
  for (const edge of edges) {
    if (edge.kind === "review") {
      counts.set(`${edge.source}>${edge.target}`, edge.count);
    }
  }
  const largest = Math.max(1, ...counts.values());
  // Column headings stand level where they fit, upright where they do not. Long
  // ones are shortened; the rows below show every name in full.
  const short = distinctLabels(members.map((member) => member.label));
  const {
    ref: boxRef,
    overflows,
    level,
    authors,
  } = useTableFit(members.length);

  return (
    <Panel>
      <h2 tabIndex={-1} className="text-base font-semibold">
        Who reviews whom?
      </h2>
      {members.length < 2 ? (
        <p className="muted mt-2 text-sm">
          Reviews between members appear once at least two members are visible.
        </p>
      ) : (
        <>
          <p className="muted mt-1 text-xs">
            Rows are pull request authors, columns are reviewers. Each number
            counts reviews submitted; a dashed cell means none on record.
          </p>
          {overflows && (
            <p className="muted mt-2 text-xs">
              Scroll sideways to see all reviewers.
            </p>
          )}
          <div
            ref={boxRef}
            role="region"
            aria-label="Who reviews whom"
            tabIndex={0}
            className="relative mt-3 overflow-x-auto rounded focus-visible:outline-offset-2"
          >
            {/* Fixed layout: the reviewers share what the authors leave. */}
            <table
              className={`w-full border-separate border-spacing-1 text-[0.9375rem] tabular-nums ${authors ? "table-fixed" : ""}`}
              style={{
                minWidth: authors
                  ? authors + members.length * CELL + (members.length + 2) * GAP
                  : undefined,
              }}
            >
              <caption className="sr-only">
                Reviews by author and reviewer
              </caption>
              <thead>
                <tr>
                  <th
                    scope="col"
                    style={{ width: authors || undefined }}
                    className={`${ROW_HEAD} muted align-bottom font-sans`}
                  >
                    Author ↓ / Reviewer →
                  </th>
                  {members.map((reviewer, index) => {
                    const cut = short[index] !== reviewer.label;
                    return (
                      <th
                        key={reviewer.id}
                        scope="col"
                        title={reviewer.label}
                        className="min-w-7 pb-1 text-center align-bottom font-mono text-xs font-semibold"
                      >
                        <span
                          data-name
                          aria-hidden={cut || undefined}
                          className={`inline-block whitespace-nowrap ${level ? "" : "rotate-180 [writing-mode:vertical-rl]"}`}
                        >
                          {short[index]}
                        </span>
                        {cut && (
                          <span className="sr-only">{reviewer.label}</span>
                        )}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {members.map((author) => (
                  <tr key={author.id}>
                    <th scope="row" className={ROW_HEAD}>
                      <span
                        data-name
                        className="block w-max max-w-[9rem] break-words sm:max-w-[18rem]"
                      >
                        {author.label}
                      </span>
                    </th>
                    {members.map((reviewer) => {
                      if (reviewer.id === author.id) {
                        return (
                          <td
                            key={reviewer.id}
                            className="muted h-11 min-w-7 rounded-lg bg-[var(--surface-subtle)] text-center"
                          >
                            <span aria-hidden="true">—</span>
                            <span className="sr-only">
                              Own work is not counted
                            </span>
                          </td>
                        );
                      }
                      const count =
                        counts.get(`${reviewer.id}>${author.id}`) ?? 0;
                      const tone =
                        count === 0
                          ? "border border-dashed border-[var(--warning)] text-[var(--warning-text)]"
                          : TONES[Math.ceil((count * 3) / largest) - 1];
                      return (
                        <td
                          key={reviewer.id}
                          className={`h-11 min-w-7 rounded-lg text-center ${tone}`}
                        >
                          <span aria-hidden="true">{count}</span>
                          <span className="sr-only">
                            {`${reviewer.label}: ${count} ${count === 1 ? "review" : "reviews"} on pull requests by ${author.label}`}
                          </span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Panel>
  );
}
