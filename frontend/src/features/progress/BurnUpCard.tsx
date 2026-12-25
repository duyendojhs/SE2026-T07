"use client";

import { useId, useState } from "react";
import type { MilestoneBurnup, MilestoneForecast } from "@/shared/api/types";
import { BurnUp } from "@/shared/components/charts/BurnUp";
import { Panel } from "@/shared/components/ui/Panel";
import { formatDay } from "@/shared/lib/format";
import { forecastRange, noRangeReason } from "./Forecast";

/** One milestone at a time, so that the chart stays readable on a phone. */
export function BurnUpCard({
  burnups,
  forecasts,
}: {
  burnups: MilestoneBurnup[];
  forecasts: MilestoneForecast[];
}): React.JSX.Element | null {
  const [chosen, setChosen] = useState<string | null>(null);
  const selectId = useId();
  const forecastOf = (name: string) =>
    forecasts.find((item) => item.milestone === name);
  // Until the reader chooses: the first milestone with work left.
  const burnup =
    burnups.find((item) => item.milestone === chosen) ??
    burnups.find((item) => forecastOf(item.milestone)?.status !== "complete") ??
    burnups[0];
  if (!burnup) return null;
  const name = burnup.milestone;
  const forecast = forecastOf(name);
  const range = forecastRange(forecast);
  const title =
    forecast?.status === "complete"
      ? `${name} is complete`
      : `When might ${name} finish?`;

  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 className="min-w-0 break-words text-base font-semibold">{title}</h2>
        {burnups.length > 1 ? (
          <div className="flex min-w-0 max-w-full items-center gap-2 text-sm">
            <label htmlFor={selectId} className="muted">
              Milestone
            </label>
            <select
              id={selectId}
              value={name}
              onChange={(event) => setChosen(event.target.value)}
              className="min-h-10 min-w-0 max-w-60 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] px-2"
            >
              {burnups.map((item) => (
                <option key={item.milestone} value={item.milestone}>
                  {item.milestone}
                </option>
              ))}
            </select>
          </div>
        ) : null}
      </div>
      {range ? (
        <p className="muted mt-1 text-sm">
          A range worked out from how many issues closed in each past week. It
          can be wrong and is not a promise.
        </p>
      ) : null}
      <div className="mt-4">
        <BurnUp
          name={`Issues of ${name}`}
          weeks={burnup.points.map((point) => ({
            label: formatDay(point.week_end),
            scope: point.scope,
            completed: point.completed,
          }))}
          forecast={range}
          noForecast={noRangeReason(forecast)}
        />
      </div>
      <div className="muted mt-3 space-y-1 text-xs">
        {burnup.undated_closed_n > 0 ? (
          <p>
            Some closed issues have no close time ({burnup.undated_closed_n}),
            so they appear only in the last point.
          </p>
        ) : null}
        <p>
          Earlier points are approximate where the date an issue joined the
          milestone was not recorded.
        </p>
      </div>
    </Panel>
  );
}
