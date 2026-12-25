"use client";

import { EmptyState } from "@/shared/components/ui/EmptyState";
import { formatNumber } from "@/shared/lib/format";
import { Figure, FILLS, Legend, type SwatchKind } from "./Figure";
import { Marks, type Mark } from "./Marks";
import { axisMax, highest, percent } from "./scale";

const KINDS: SwatchKind[] = ["solid", "second"];
// Told apart by their line style as well as by the label above.
const LINES = ["solid", "dashed", "dotted"] as const;

const hours = (value: number | null): string =>
  value === null ? "no data" : `${formatNumber(value)} h`;

/**
 * The medians of two phases and three percentiles of the whole, on one hour
 * scale from zero.
 */
export function PhaseBar({
  name,
  sample,
  phases,
  percentiles,
}: {
  name: string;
  /** Number of merged pull requests behind the figures. */
  sample: number;
  phases: [
    { name: string; hours: number | null },
    { name: string; hours: number | null },
  ];
  percentiles: { p50: number | null; p75: number | null; p90: number | null };
}): React.JSX.Element {
  const marks = [
    { key: "P50", value: percentiles.p50 },
    { key: "P75", value: percentiles.p75 },
    { key: "P90", value: percentiles.p90 },
  ];
  if (sample === 0 || percentiles.p50 === null) {
    return <EmptyState title="No merged pull requests to measure yet" />;
  }
  const together = (phases[0].hours ?? 0) + (phases[1].hours ?? 0);
  const max = axisMax(highest([together, ...marks.map((m) => m.value ?? 0)]));
  const first = percent(phases[0].hours ?? 0, max);
  const spans = [
    { left: 0, width: first },
    { left: first, width: percent(phases[1].hours ?? 0, max) },
  ];
  // A phase with no width has nothing to point at; the legend still says it.
  const reading: Mark[] = phases
    .map((phase, i) => ({
      key: phase.name,
      box: {
        left: `${spans[i].left}%`,
        width: `${spans[i].width}%`,
        top: 0,
        height: "1.75rem",
      },
      anchor: spans[i].left + spans[i].width / 2,
      lines: [phase.name, `Median ${hours(phase.hours)}`],
    }))
    .filter((_, i) => spans[i].width > 0);

  return (
    <Figure
      name={name}
      sample={sample}
      table={{
        columns: ["Measure", "Hours"],
        rows: [
          ...phases.map((p) => [`${p.name}, median`, hours(p.hours)]),
          ...marks.map((m) => [`${m.key} of the whole`, hours(m.value)]),
        ],
      }}
    >
      <Legend
        items={phases.map((p, i) => ({
          kind: KINDS[i],
          label: `${p.name}: ${hours(p.hours)}`,
        }))}
      />
      <ul className="mb-2 flex flex-wrap gap-x-4 text-xs tabular-nums">
        {marks.map((mark, i) => (
          <li key={mark.key} className="flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="inline-block h-3 border-l-2 border-[var(--foreground)]"
              style={{ borderLeftStyle: LINES[i] }}
            />
            {mark.key} {hours(mark.value)}
          </li>
        ))}
      </ul>
      <div className="relative h-[5.25rem]">
        <div aria-hidden="true" className="absolute inset-x-0 top-0 h-7">
          {spans.map((span, i) => (
            <span
              key={i}
              data-testid="phase"
              className={`absolute inset-y-0 rounded-sm ${i === 1 ? "border-l-2 border-[var(--surface)]" : ""}`}
              style={{
                ...FILLS[KINDS[i]],
                left: `${span.left}%`,
                width: `${span.width}%`,
              }}
            />
          ))}
        </div>
        <div
          aria-hidden="true"
          className="absolute inset-x-0 top-9 h-12 border-b border-[var(--chart-grid)]"
        >
          {marks.map((mark, i) =>
            mark.value === null ? null : (
              <span
                key={mark.key}
                data-testid={`mark-${mark.key}`}
                className="absolute inset-y-0 border-l-2 border-[var(--foreground)]"
                style={{
                  left: `${percent(mark.value, max)}%`,
                  borderLeftStyle: LINES[i],
                }}
              >
                {/* One row each, so that close marks keep their names apart;
                    near the end the name turns to the left of its line. */}
                <span
                  className={`absolute z-10 whitespace-nowrap bg-[var(--surface)] px-1 text-xs leading-4 ${percent(mark.value, max) > 85 ? "right-full" : "left-0"}`}
                  style={{ top: `${i}rem` }}
                >
                  {mark.key}
                </span>
              </span>
            ),
          )}
        </div>
        <Marks name={`${name}, by phase`} marks={reading} />
      </div>
      <div
        aria-hidden="true"
        className="muted mt-1 flex justify-between text-xs tabular-nums"
      >
        <span>0 h</span>
        <span>{formatNumber(max / 2)} h</span>
        <span>{formatNumber(max)} h</span>
      </div>
      <p className="muted mt-2 text-xs">
        Each part is its own median, so the two do not add up to the P50 of the
        whole.
      </p>
    </Figure>
  );
}
