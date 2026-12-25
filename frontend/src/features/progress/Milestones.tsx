import type {
  MetricKpi,
  MilestoneBurnup,
  MilestoneForecast,
} from "@/shared/api/types";
import { ProgressBar } from "@/shared/components/charts/ProgressBar";
import { Badge } from "@/shared/components/ui/Badge";
import { Panel } from "@/shared/components/ui/Panel";
import {
  formatKpiValue,
  isWeakSignal,
  metaNumber,
  metaString,
} from "@/shared/lib/format";
import { ForecastSummary } from "./Forecast";

export function Milestones({
  milestones,
  forecasts,
  burnups,
}: {
  milestones: MetricKpi[];
  forecasts: MilestoneForecast[];
  burnups: MilestoneBurnup[];
}): React.JSX.Element {
  return (
    <Panel>
      <h2 className="text-base font-semibold">Milestones</h2>
      <p className="muted mt-1 text-xs">
        A dotted line on a bar marks how much of the time to the due date has
        passed.
      </p>
      <ul className="mt-3 divide-y divide-[var(--border)]">
        {milestones.map((metric) => {
          const name = metaString(metric, "milestone");
          const percent = metaNumber(metric, "percent");
          const done = metaNumber(metric, "done");
          const total = metaNumber(metric, "total");
          const elapsed = burnups.find(
            (item) => item.milestone === name,
          )?.time_elapsed_percent;
          const forecast = forecasts.find((item) => item.milestone === name);
          return (
            <li
              key={name ?? metric.n}
              className="grid gap-3 py-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.3fr)] md:items-start"
            >
              <div className="min-w-0">
                <p className="break-words font-semibold">
                  {name ?? "Milestone"}
                </p>
                <p className="text-sm tabular-nums">
                  <span data-testid="milestone-label">
                    {metaString(metric, "label") ?? `${metric.n} issues`}
                  </span>{" "}
                  <span className="muted" data-testid="milestone-percent">
                    {percent !== null
                      ? `${percent.toFixed(1)}%`
                      : formatKpiValue(metric)}
                  </span>
                </p>
                <p className="mt-1 text-xs">
                  {isWeakSignal(metric) ? (
                    <Badge tone="warning">Weak signal</Badge>
                  ) : null}{" "}
                  <span className="muted">n = {metric.n}</span>
                </p>
              </div>
              {done !== null && total !== null ? (
                <ProgressBar
                  name={name ?? "Milestone"}
                  done={done}
                  total={total}
                  marker={
                    // With everything closed the mark would read as late or early.
                    typeof elapsed === "number" && done < total
                      ? { percent: elapsed, label: "Time passed" }
                      : null
                  }
                />
              ) : (
                <span />
              )}
              {forecast ? <ForecastSummary forecast={forecast} /> : <span />}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
