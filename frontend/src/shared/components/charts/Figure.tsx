"use client";

import { useId, useState } from "react";
import { Badge } from "@/shared/components/ui/Badge";

/** Fewer observations than this make a small sample (backend WEAK_SIGNAL_MIN_N). */
export const SMALL_SAMPLE = 6;

export interface TableData {
  columns: string[];
  rows: Array<Array<string | number>>;
}

/** A number that is no number, or a missing cell, has nothing to show. */
function shownCell(cell: string | number | undefined): string | number {
  return typeof cell === "string" || Number.isFinite(cell)
    ? (cell as string | number)
    : "no data";
}

/** A named chart with the same numbers as a table for screen readers. */
export function Figure({
  name,
  table,
  sample,
  smallMarks = false,
  children,
}: {
  name: string;
  table: TableData;
  /** Number of observations behind the chart, when it has one. */
  sample?: number;
  /**
   * Its marks can be too small for a finger. On a phone the numbers can then
   * be shown as a table instead.
   */
  smallMarks?: boolean;
  children: React.ReactNode;
}): React.JSX.Element {
  const [shown, setShown] = useState(false);
  const tableId = useId();
  return (
    <figure aria-label={name} className="min-w-0">
      {sample !== undefined && sample < SMALL_SAMPLE ? (
        <p className="mb-2 text-xs">
          <Badge tone="warning">Small sample (n = {sample})</Badge>{" "}
          <span className="muted">read these figures with care</span>
        </p>
      ) : null}
      {children}
      {smallMarks ? (
        <button
          type="button"
          aria-expanded={shown}
          aria-controls={tableId}
          onClick={() => setShown(!shown)}
          className="mt-2 inline-flex min-h-10 items-center rounded-lg border border-[var(--control-border)] px-3 text-sm font-semibold sm:hidden"
        >
          {shown ? "Hide numbers" : "Show numbers"}
        </button>
      ) : null}
      <div
        id={tableId}
        className={
          shown
            ? "mt-2 text-xs tabular-nums sm:sr-only [&_table]:w-full [&_td]:p-1 [&_th]:p-1 [&_th]:text-left [&_tr]:border-b [&_tr]:border-[var(--border)]"
            : "sr-only"
        }
      >
        <table>
          <caption>{name}</caption>
          <thead>
            <tr>
              {table.columns.map((column) => (
                <th key={column} scope="col">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map(([head, ...cells], row) => (
              <tr key={row}>
                <th scope="row">{head}</th>
                {cells.map((cell, index) => (
                  <td key={index}>{shownCell(cell)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}

export type SwatchKind =
  | "solid"
  | "second"
  | "dashed"
  | "dotted"
  | "warningDashed"
  | "warning"
  | "success";

/** Kinds shown in a legend as a line rather than a block. */
const LINE_KINDS: SwatchKind[] = ["dashed", "dotted", "warningDashed"];

/** How each kind of mark is filled. Series also keep a fixed order, a legend and a table. */
export const FILLS: Record<SwatchKind, React.CSSProperties> = {
  solid: { background: "var(--chart-1)" },
  second: { background: "var(--chart-2)" },
  dashed: {
    background:
      "repeating-linear-gradient(90deg, var(--muted) 0 5px, transparent 5px 8px)",
  },
  dotted: {
    background:
      "repeating-linear-gradient(90deg, var(--warning) 0 2px, transparent 2px 5px)",
  },
  warningDashed: {
    background:
      "repeating-linear-gradient(90deg, var(--warning) 0 5px, transparent 5px 8px)",
  },
  warning: { background: "var(--warning)" },
  success: { background: "var(--success)" },
};

export function Legend({
  items,
}: {
  items: Array<{ kind: SwatchKind; label: string }>;
}): React.JSX.Element {
  return (
    <ul className="muted mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {items.map(({ kind, label }) => (
        <li key={label} className="flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={`inline-block w-3 rounded-sm ${LINE_KINDS.includes(kind) ? "h-0.5" : "h-3"}`}
            style={FILLS[kind]}
          />
          {label}
        </li>
      ))}
    </ul>
  );
}
