"use client";

import { EmptyState } from "@/shared/components/ui/EmptyState";
import { formatNumber } from "@/shared/lib/format";
import { Figure, Legend } from "./Figure";
import { Marks } from "./Marks";
import { WeekPlot } from "./WeekPlot";
import {
  areaPaths,
  axisMax,
  highest,
  linePaths,
  percent,
  plotPoints,
  slotCentre,
} from "./scale";

export interface TrendPoint {
  label: string;
  /** `null` when the week has nothing to measure: a gap, not a zero. */
  value: number | null;
  /** Observations behind the value. */
  n: number;
}

/** A weekly value as a line over its area, with an optional target. */
export function TrendLine({
  name,
  valueName,
  unit,
  sampleName,
  points,
  target,
}: {
  name: string;
  valueName: string;
  /** Short unit written after a number, such as "h". */
  unit: string;
  /** What `n` counts, in the plural. */
  sampleName: string;
  points: TrendPoint[];
  target?: { value: number; label: string } | null;
}): React.JSX.Element {
  const values = points.map((point) => point.value);
  const measured = values.filter((value): value is number =>
    Number.isFinite(value),
  );
  if (measured.length === 0) {
    return <EmptyState title={`No ${valueName.toLowerCase()} to show yet`} />;
  }
  const max = axisMax(highest([...measured, target?.value ?? 0]));
  const plotted = plotPoints(values, max);
  const shown = (value: number | null): string =>
    value === null ? "no data" : `${formatNumber(value)} ${unit}`;
  const targetText = target ? `${target.label}: ${shown(target.value)}` : "";

  return (
    <Figure
      name={name}
      sample={points.reduce((sum, point) => sum + point.n, 0)}
      table={{
        columns: ["Week", valueName, sampleName],
        rows: points.map((p) => [p.label, shown(p.value), p.n]),
      }}
    >
      {target ? (
        <Legend
          items={[
            { kind: "solid", label: valueName },
            { kind: "dashed", label: targetText },
          ]}
        />
      ) : null}
      <WeekPlot labels={points.map((p) => p.label)} max={max} unit={unit}>
        <Marks
          band
          name={`${name}, by week`}
          marks={points.map((p, i) => ({
            key: p.label,
            box: {
              left: `${(i * 100) / points.length}%`,
              width: `${100 / points.length}%`,
              height: "100%",
            },
            anchor: slotCentre(i, points.length),
            lines: [
              p.label,
              `${valueName}: ${shown(p.value)}`,
              `${sampleName}: ${p.n}`,
              ...(target ? [targetText] : []),
            ],
          }))}
        />
        <div className="pointer-events-none absolute inset-0">
          <svg
            aria-hidden="true"
            className="absolute inset-0 h-full w-full overflow-visible"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
          >
            {areaPaths(plotted).map((d) => (
              <path key={d} d={d} fill="var(--chart-1)" fillOpacity="0.1" />
            ))}
            {target ? (
              <line
                data-testid="target-line"
                x1="0"
                x2="100"
                y1={100 - percent(target.value, max)}
                y2={100 - percent(target.value, max)}
                stroke="var(--muted)"
                strokeWidth="1.5"
                strokeDasharray="6 4"
                vectorEffect="non-scaling-stroke"
              />
            ) : null}
            {linePaths(plotted).map((d) => (
              <path
                key={d}
                data-testid="trend-line"
                d={d}
                fill="none"
                stroke="var(--chart-1)"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>
          {plotted.map((point, i) =>
            point ? (
              <span
                key={i}
                aria-hidden="true"
                data-testid="trend-dot"
                className="absolute h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[var(--chart-1)] bg-[var(--surface)]"
                style={{ left: `${point.x}%`, top: `${point.y}%` }}
              />
            ) : null,
          )}
        </div>
      </WeekPlot>
    </Figure>
  );
}
