import Link from "next/link";
import { EmptyState } from "@/shared/components/ui/EmptyState";
import { Badge, type BadgeTone } from "@/shared/components/ui/Badge";
import { Figure } from "./Figure";
import { percent } from "./scale";

export interface RankedItem {
  key: string;
  label: string;
  count: number;
  href: string;
  /** The level in words with its colour, so colour is never the only sign. */
  level: { name: string; tone: BadgeTone };
}

const BARS: Record<BadgeTone, string> = {
  neutral: "bg-[var(--muted)]",
  info: "bg-[var(--chart-1)]",
  success: "bg-[var(--success)]",
  warning: "bg-[var(--warning)]",
  danger: "bg-[var(--danger)]",
};

/** Counts from most to least; each row is a link. Values are in the text. */
export function RankedBars({
  name,
  countName,
  items,
}: {
  name: string;
  /** What a count counts, in the plural. */
  countName: string;
  items: RankedItem[];
}): React.JSX.Element {
  if (items.length === 0) return <EmptyState title={`No ${countName} now`} />;
  const sorted = [...items].sort((a, b) => b.count - a.count);
  const max = sorted[0].count;
  return (
    <Figure
      name={name}
      table={{
        columns: ["Kind", countName, "Level"],
        rows: sorted.map((i) => [i.label, i.count, i.level.name]),
      }}
    >
      <ul className="space-y-2 text-sm">
        {sorted.map((item) => (
          <li key={item.key}>
            <Link
              href={item.href}
              className="block min-h-10 rounded-lg px-1 py-1 hover:bg-[var(--surface-subtle)]"
            >
              <span className="flex items-start justify-between gap-3">
                <span className="min-w-0 break-words">{item.label}</span>
                <span className="flex shrink-0 items-center gap-2">
                  <Badge tone={item.level.tone}>{item.level.name}</Badge>
                  <span className="font-semibold tabular-nums">
                    {item.count}
                  </span>
                </span>
              </span>
              <span
                aria-hidden="true"
                className="mt-1 block h-2 rounded bg-[var(--surface-subtle)]"
              >
                <span
                  data-testid="rank-bar"
                  className={`block h-full rounded ${BARS[item.level.tone]}`}
                  style={{ width: `${percent(item.count, max)}%` }}
                />
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Figure>
  );
}
