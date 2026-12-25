"use client";

import { useEffect, useRef, useState } from "react";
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

/** Whether a box has more content than it shows. */
function useOverflows(
  columns: number,
): [React.RefObject<HTMLDivElement>, boolean] {
  const ref = useRef<HTMLDivElement>(null);
  const [overflows, setOverflows] = useState(false);
  useEffect(() => {
    const box = ref.current;
    if (!box || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() =>
      setOverflows(box.scrollWidth > box.clientWidth),
    );
    // The table too: it can grow while its box stays the same.
    for (const element of [box, ...box.children]) observer.observe(element);
    return () => observer.disconnect();
  }, [columns]);
  return [ref, overflows];
}

/** Whether the table needs more than half of a two-column page. */
export function needsFullWidth(members: CollaborationNode[]): boolean {
  const longest = Math.max(0, ...members.map((member) => member.label.length));
  // About 7 px per character of a name, 30 px per column.
  return Math.min(40, longest) * 7.2 + members.length * 30 > 440;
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
  // Column headings stand upright so that the columns stay narrow. Long ones
  // are shortened; the rows below show every name in full.
  const short = distinctLabels(members.map((member) => member.label));
  const [boxRef, overflows] = useOverflows(members.length);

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
            <table className="border-separate border-spacing-0.5 text-sm tabular-nums">
              <caption className="sr-only">
                Reviews by author and reviewer
              </caption>
              <thead>
                <tr>
                  <th
                    scope="col"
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
                        className="w-7 min-w-7 pb-1 text-center align-bottom font-mono text-xs font-semibold"
                      >
                        <span
                          data-name
                          aria-hidden={cut || undefined}
                          className="inline-block rotate-180 whitespace-nowrap [writing-mode:vertical-rl]"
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
                            className="muted h-9 w-7 min-w-7 rounded bg-[var(--surface-subtle)] text-center"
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
                          className={`h-9 min-w-7 rounded text-center ${tone}`}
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
