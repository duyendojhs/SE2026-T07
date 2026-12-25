"use client";

import { EmptyState } from "@/shared/components/ui/EmptyState";
import { Figure, FILLS, Legend, type SwatchKind } from "./Figure";
import { Marks } from "./Marks";
import { WeekPlot } from "./WeekPlot";
import { axisMax, highest, percent, slotCentre } from "./scale";

export interface Series {
  name: string;
  /** One count per week, in the order of the weeks. */
  values: number[];
}

const KINDS: SwatchKind[] = ["solid", "second"];

/** Two counts per week side by side. */
export function WeeklyBars({
  name,
  weeks,
  series,
}: {
  name: string;
  weeks: string[];
  series: [Series, Series];
}): React.JSX.Element {
  if (weeks.length === 0) return <EmptyState title="No weekly data yet" />;
  const max = axisMax(highest(series.flatMap(({ values }) => values)));
  const slot = 100 / weeks.length;
  return (
    <Figure
      name={name}
      smallMarks
      table={{
        columns: ["Week", ...series.map((s) => s.name)],
        rows: weeks.map((week, i) => [week, ...series.map((s) => s.values[i])]),
      }}
    >
      <Legend
        items={series.map((s, i) => ({ kind: KINDS[i], label: s.name }))}
      />
      <WeekPlot labels={weeks} max={max}>
        <Marks
          band
          name={`${name}, by week`}
          marks={weeks.map((week, i) => ({
            key: week,
            box: { left: `${i * slot}%`, width: `${slot}%`, height: "100%" },
            anchor: slotCentre(i, weeks.length),
            lines: [week, ...series.map((s) => `${s.name}: ${s.values[i]}`)],
          }))}
        />
        <div className="pointer-events-none absolute inset-0">
          {weeks.map((week, i) => (
            <div
              key={week}
              aria-hidden="true"
              className="absolute inset-y-0 flex items-end justify-center gap-0.5"
              style={{ left: `${i * slot}%`, width: `${slot}%` }}
            >
              {series.map((s, index) => (
                <span
                  key={s.name}
                  data-testid="bar"
                  className="w-[35%] max-w-6 rounded-t"
                  style={{
                    ...FILLS[KINDS[index]],
                    height: `${percent(s.values[i], max)}%`,
                  }}
                />
              ))}
            </div>
          ))}
        </div>
      </WeekPlot>
    </Figure>
  );
}
