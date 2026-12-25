import { Badge } from "@/shared/components/ui/Badge";

/** Fewer observations than this make a small sample (backend WEAK_SIGNAL_MIN_N). */
export const SMALL_SAMPLE = 6;

export interface TableData {
  columns: string[];
  rows: Array<Array<string | number>>;
}

/** A named chart with the same numbers as a table for screen readers. */
export function Figure({
  name,
  table,
  sample,
  children,
}: {
  name: string;
  table: TableData;
  /** Number of observations behind the chart, when it has one. */
  sample?: number;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <figure aria-label={name} className="min-w-0">
      {sample !== undefined && sample < SMALL_SAMPLE ? (
        <p className="mb-2 text-xs">
          <Badge tone="warning">Small sample</Badge>{" "}
          <span className="muted">read these figures with care</span>
        </p>
      ) : null}
      {children}
      <div className="sr-only">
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
                  <td key={index}>{cell}</td>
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
  | "hatched"
  | "dashed"
  | "dotted"
  | "warningDashed"
  | "warning"
  | "success";

/** Kinds shown in a legend as a line rather than a block. */
const LINE_KINDS: SwatchKind[] = ["dashed", "dotted", "warningDashed"];

/** How each kind of mark is filled. Series differ in pattern, not only colour. */
export const FILLS: Record<SwatchKind, React.CSSProperties> = {
  solid: { background: "var(--chart-1)" },
  hatched: {
    background:
      "repeating-linear-gradient(45deg, var(--chart-2) 0 3px, var(--primary-soft) 3px 5px)",
  },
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
  warning: {
    background:
      "repeating-linear-gradient(135deg, var(--warning) 0 4px, var(--warning-text) 4px 6px)",
  },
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
