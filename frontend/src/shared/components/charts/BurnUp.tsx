"use client";

import { EmptyState } from "@/shared/components/ui/EmptyState";
import { Figure, Legend } from "./Figure";
import { Marks } from "./Marks";
import { WeekPlot } from "./WeekPlot";
import {
  axisMax,
  highest,
  linePaths,
  percent,
  plotPoints,
  slotCentre,
} from "./scale";

/** Further ahead than this the history would be squeezed out of the plot. */
const MAX_AHEAD = 26;

export interface BurnWeek {
  label: string;
  scope: number;
  completed: number;
}

const weeksText = (weeks: number): string =>
  `${weeks} ${weeks === 1 ? "week" : "weeks"}`;

/** Completed and total work per week, and when the rest may be done. */
export function BurnUp({
  name,
  weeks,
  forecast,
  noForecast = "No forecast yet.",
}: {
  name: string;
  /** Oldest first; the last one is today. */
  weeks: BurnWeek[];
  forecast: { p50Weeks: number; p80Weeks: number } | null;
  /** Why there is no forecast. */
  noForecast?: string;
}): React.JSX.Element {
  if (weeks.length === 0)
    return <EmptyState title="No milestone history yet" />;
  const today = weeks[weeks.length - 1];
  const ahead = forecast
    ? Math.min(MAX_AHEAD, Math.ceil(forecast.p80Weeks))
    : 0;
  const count = weeks.length + ahead;
  const labels = [
    ...weeks.map((week) => week.label),
    ...Array.from({ length: ahead }, (_, i) => `+${i + 1} wk`),
  ];
  const max = axisMax(highest(weeks.map((week) => week.scope)));
  const pad = Array<null>(ahead).fill(null);
  const completed = plotPoints([...weeks.map((w) => w.completed), ...pad], max);
  const scope = plotPoints(
    [...weeks.map((w) => w.scope), ...Array<number>(ahead).fill(today.scope)],
    max,
  );
  const now = slotCentre(weeks.length - 1, count);
  const from = `${now} ${100 - percent(today.completed, max)}`;
  const goal = 100 - percent(today.scope, max);
  // A date past the edge of the plot keeps its slope and is cut at the edge.
  const end = (after: number): number => now + (after * 100) / count;
  const summary = forecast
    ? `P50 in ${weeksText(forecast.p50Weeks)}, P80 in ${weeksText(forecast.p80Weeks)}`
    : noForecast;

  return (
    <Figure
      name={name}
      smallMarks
      table={{
        columns: ["Week", "Completed", "Scope"],
        rows: [
          ...weeks.map((w) => [w.label, w.completed, w.scope]),
          ["Forecast", summary, ""],
        ],
      }}
    >
      <Legend
        items={[
          { kind: "solid", label: "Completed" },
          { kind: "dashed", label: "Scope" },
          ...(forecast
            ? [
                { kind: "warningDashed" as const, label: "P50 forecast" },
                { kind: "dotted" as const, label: "P80 forecast" },
              ]
            : []),
        ]}
      />
      <p className="mb-4 text-xs font-semibold">{summary}</p>
      <WeekPlot labels={labels} max={max}>
        <Marks
          band
          name={`${name}, by week`}
          marks={weeks.map((week, i) => ({
            key: week.label,
            box: {
              left: `${(i * 100) / count}%`,
              width: `${100 / count}%`,
              height: "100%",
            },
            anchor: slotCentre(i, count),
            lines: [
              week.label,
              `Completed: ${week.completed}`,
              `Scope: ${week.scope}`,
            ],
          }))}
        />
        <div className="pointer-events-none absolute inset-0">
          <svg
            aria-hidden="true"
            className="absolute inset-0 h-full w-full overflow-hidden"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
          >
            {forecast ? (
              <>
                <path
                  data-testid="forecast-range"
                  d={`M${from} L${end(forecast.p50Weeks)} ${goal} L${end(forecast.p80Weeks)} ${goal} Z`}
                  fill="var(--warning)"
                  fillOpacity="0.15"
                />
                {[forecast.p50Weeks, forecast.p80Weeks].map((after, i) => (
                  <path
                    key={i}
                    data-testid={i === 0 ? "forecast-p50" : "forecast-p80"}
                    d={`M${from} L${end(after)} ${goal}`}
                    fill="none"
                    stroke="var(--warning)"
                    strokeWidth="2"
                    strokeDasharray={i === 0 ? "7 4" : "2 3"}
                    vectorEffect="non-scaling-stroke"
                  />
                ))}
              </>
            ) : null}
            {linePaths(scope).map((d) => (
              <path
                key={d}
                d={d}
                fill="none"
                stroke="var(--muted)"
                strokeWidth="1.5"
                strokeDasharray="6 4"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            {linePaths(completed).map((d) => (
              <path
                key={d}
                d={d}
                fill="none"
                stroke="var(--chart-1)"
                strokeWidth="2"
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>
          <span
            aria-hidden="true"
            className="absolute inset-y-0 border-l border-[var(--foreground)]"
            style={{ left: `${now}%` }}
          />
          <span
            aria-hidden="true"
            className="muted absolute bottom-full mb-0.5 whitespace-nowrap"
            style={{ left: `${now}%`, transform: `translateX(-${now}%)` }}
          >
            Today
          </span>
          {completed.map((point, i) =>
            point && (count <= 12 || i === weeks.length - 1) ? (
              <span
                key={i}
                aria-hidden="true"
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
