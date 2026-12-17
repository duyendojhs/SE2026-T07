"use client";

import { useApi } from "@/shared/api/useApi";
import type { MetricKpi, ProgressPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import {
  formatKpiValue,
  formatNumber,
  isWeakSignal,
  metaBoolean,
  metaNumber,
  metaString,
} from "@/shared/lib/format";

function MilestoneCard({
  metric,
}: {
  metric: MetricKpi;
}): React.JSX.Element | null {
  const hidden = metaBoolean(metric, "hidden") === true;
  const label = metaString(metric, "label") ?? `${metric.n} issues`;
  const percent = metaNumber(metric, "percent");
  const milestoneName = metaString(metric, "milestone") ?? "Milestone";
  if (hidden || metric.value === null) return null;
  return (
    <li className="surface shell-border rounded-lg border p-4">
      <p className="font-semibold">{milestoneName}</p>
      <p className="mt-1 text-2xl font-bold" data-testid="milestone-percent">
        {percent !== null ? `${percent.toFixed(1)}%` : formatKpiValue(metric)}
      </p>
      <p className="muted mt-1 text-sm" data-testid="milestone-label">
        {label}
      </p>
      {isWeakSignal(metric) ? (
        <p className="mt-2 text-xs">
          <span className="rounded bg-amber-100 px-2 py-1 font-semibold text-amber-900">
            Weak signal
          </span>{" "}
          <span className="muted">n = {metric.n}</span>
        </p>
      ) : null}
    </li>
  );
}

function ProgressContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<ProgressPayload>(
    `/api/v1/tenants/${slug}/progress`,
  );

  if (loading) return <p role="status">Loading progress…</p>;
  if (error) {
    return (
      <Panel>
        <p>{error}</p>
        <button
          type="button"
          onClick={reload}
          className="mt-4 rounded border border-[var(--border)] px-4 py-2"
        >
          Retry
        </button>
      </Panel>
    );
  }
  if (!data) return <Panel>No progress data.</Panel>;

  const scope = data.scope_change;
  const scopeStatus = metaString(scope, "status");
  const scopeUnknown = scope.value === null || scopeStatus === "unknown";
  const visibleMilestones = data.milestones.filter(
    (metric) => metaBoolean(metric, "hidden") !== true && metric.value !== null,
  );
  const weeklyMax = Math.max(
    0,
    ...data.series.flatMap((week) => [
      week.issues_opened,
      week.issues_closed,
      week.prs_merged,
    ]),
  );
  const weeklyBar = (count: number, color: string): React.JSX.Element => (
    <div className="min-w-24">
      <span>{count}</span>
      <div className="mt-1 h-2 rounded bg-[var(--border)]" aria-hidden="true">
        <div
          className={`h-2 rounded ${color}`}
          style={{ width: `${weeklyMax > 0 ? (count / weeklyMax) * 100 : 0}%` }}
        />
      </div>
    </div>
  );

  return (
    <div className="space-y-8">
      <Panel>
        <h2 className="text-xl font-semibold">
          Last {data.weeks} weeks (issues and merged PRs)
        </h2>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <caption className="caption-top pb-2 text-left text-sm muted">
              Each weekly value is a count; its sample size n equals that count.
              All bars share one scale.
            </caption>
            <thead>
              <tr className="border-b border-[var(--border)]">
                <th className="py-2 pr-4">Week starting</th>
                <th className="py-2 pr-4">Issues opened</th>
                <th className="py-2 pr-4">Issues closed</th>
                <th className="py-2 pr-4">PRs merged</th>
              </tr>
            </thead>
            <tbody>
              {data.series.map((week) => (
                <tr
                  key={week.week_start}
                  className="border-b border-[var(--border)]"
                >
                  <td className="py-2 pr-4 break-all">{week.week_start}</td>
                  <td className="py-2 pr-4">
                    {weeklyBar(week.issues_opened, "bg-sky-700")}
                  </td>
                  <td className="py-2 pr-4">
                    {weeklyBar(week.issues_closed, "bg-emerald-700")}
                  </td>
                  <td className="py-2 pr-4">
                    {weeklyBar(week.prs_merged, "bg-violet-700")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      <Panel>
        <h2 className="text-xl font-semibold">Milestones</h2>
        {data.has_milestones && visibleMilestones.length > 0 ? (
          <ul className="mt-4 grid gap-4 sm:grid-cols-2">
            {visibleMilestones.map((metric) => (
              <MilestoneCard
                key={`${metric.key}-${metaString(metric, "milestone") ?? metric.n}`}
                metric={metric}
              />
            ))}
          </ul>
        ) : (
          <p className="muted mt-3" data-testid="no-milestones">
            {data.throughput_fallback?.reason ??
              "No milestones found; showing weekly throughput instead."}
          </p>
        )}
        {!data.has_milestones && data.throughput_fallback ? (
          <p className="mt-2 text-sm">
            Throughput:{" "}
            <strong>
              {formatKpiValue(data.throughput_fallback.metric)}{" "}
              {data.throughput_fallback.metric.unit}
            </strong>{" "}
            <span className="muted">
              (n = {data.throughput_fallback.metric.n})
            </span>
          </p>
        ) : null}
      </Panel>

      <Panel>
        <h2 className="text-xl font-semibold">Scope change</h2>
        {scopeUnknown ? (
          <p className="muted mt-3" data-testid="scope-change-unknown">
            Unknown — no milestone assignment timestamps are recorded yet, so
            scope change cannot be computed.
          </p>
        ) : (
          <p className="mt-3">
            <strong>{formatNumber(scope.value)}</strong>{" "}
            {scope.unit ? <span className="muted">({scope.unit})</span> : null}{" "}
            <span className="muted">n = {scope.n}</span>
          </p>
        )}
      </Panel>
    </div>
  );
}

export function ProgressView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <ProgressContent slug={slug} />}
    </RequireTenant>
  );
}
