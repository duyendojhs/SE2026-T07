"use client";

import { EmptyState } from "@/shared/components/ui/EmptyState";
import { Figure, FILLS, Legend, type SwatchKind } from "./Figure";
import { Marks } from "./Marks";
import { percent } from "./scale";

const KINDS: SwatchKind[] = ["success", "solid", "warning"];

type Three<T> = [T, T, T];

/** Each row is one whole, split by age from youngest to oldest. */
export function AgeBars({
  name,
  groups,
  rows,
}: {
  name: string;
  /** Names of the three age groups, youngest first. */
  groups: Three<string>;
  rows: Array<{ label: string; counts: Three<number> }>;
}): React.JSX.Element {
  const total = (counts: Three<number>): number =>
    counts[0] + counts[1] + counts[2];
  if (rows.every((row) => total(row.counts) === 0)) {
    return <EmptyState title="Nothing is open" />;
  }
  return (
    <Figure
      name={name}
      smallMarks
      table={{
        columns: ["Kind", ...groups],
        rows: rows.map((row) => [row.label, ...row.counts]),
      }}
    >
      <Legend items={groups.map((label, i) => ({ kind: KINDS[i], label }))} />
      <div className="space-y-3 text-sm">
        {rows.map((row) => {
          const all = total(row.counts);
          let start = 0;
          const parts = row.counts.map((count, i) => {
            const part = { count, i, left: start, width: percent(count, all) };
            start += part.width;
            return part;
          });
          const present = parts.filter((part) => part.count > 0);
          return (
            <div key={row.label}>
              <p className="flex flex-wrap justify-between gap-x-3">
                <span className="font-semibold">{row.label}</span>
                <span className="muted tabular-nums">{all} open</span>
              </p>
              <div className="relative mt-1 h-7">
                <div
                  aria-hidden="true"
                  className="absolute inset-0 overflow-hidden rounded bg-[var(--surface-subtle)]"
                >
                  {present.map((part) => (
                    <span
                      key={part.i}
                      data-testid="age-part"
                      className="absolute inset-y-0 border-r-2 border-[var(--surface)]"
                      style={{
                        ...FILLS[KINDS[part.i]],
                        left: `${part.left}%`,
                        width: `${part.width}%`,
                      }}
                    />
                  ))}
                </div>
                {present.length > 0 ? (
                  <Marks
                    name={`${row.label}, by age`}
                    marks={present.map((part) => ({
                      key: groups[part.i],
                      box: {
                        left: `${part.left}%`,
                        width: `${part.width}%`,
                        height: "100%",
                      },
                      anchor: part.left + part.width / 2,
                      lines: [row.label, `${groups[part.i]}: ${part.count}`],
                    }))}
                  />
                ) : null}
              </div>
              {/* The numbers as text: a narrow part has no room for one. */}
              <p aria-hidden="true" className="muted mt-1 text-xs tabular-nums">
                {parts
                  .map((part) => `${groups[part.i]}: ${part.count}`)
                  .join(" · ")}
              </p>
            </div>
          );
        })}
      </div>
    </Figure>
  );
}
