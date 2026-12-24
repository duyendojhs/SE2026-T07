"use client";

import { useEffect, useRef, useState } from "react";
import { apiUrl } from "@/shared/api/http";
import { useApi } from "@/shared/api/useApi";
import type {
  MetricKpi,
  MilestoneForecast,
  ProgressPayload,
} from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { RepoReplay } from "./RepoReplay";
import {
  formatKpiValue,
  formatNumber,
  isWeakSignal,
  metaBoolean,
  metaNumber,
  metaString,
} from "@/shared/lib/format";

// Stays put while the table scrolls sideways; the inset shadow is its right edge.
const WEEK_CELL =
  "sticky left-0 bg-[var(--surface)] py-2 pr-2 shadow-[inset_-1px_0_0_var(--border)]";

function formatWeekStart(value: string): string {
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(value);
  return match ? match[1] : value;
}

function MilestoneCard({
  metric,
}: {
  metric: MetricKpi;
}): React.JSX.Element | null {
  const hidden = metaBoolean(metric, "hidden") === true;
  const label = metaString(metric, "label") ?? `${metric.n} issues`;
  const percent = metaNumber(metric, "percent");
  const milestoneName = metaString(metric, "milestone") ?? "Milestone";
  if (hidden || metric.value === null || metric.n === 0) return null;
  return (
    <li className="surface shell-border rounded-lg border p-4">
      <p className="font-semibold">{milestoneName}</p>
      <p className="mt-1 text-2xl font-bold" data-testid="milestone-percent">
        {percent !== null ? `${percent.toFixed(1)}%` : formatKpiValue(metric)}
      </p>
      <p className="muted mt-1 text-sm" data-testid="milestone-label">
        {label}
      </p>
      <p className="mt-2 text-xs">
        {isWeakSignal(metric) ? (
          <span className="rounded bg-amber-100 px-2 py-1 font-semibold text-amber-900">
            Weak signal
          </span>
        ) : null}{" "}
        <span className="muted">n = {metric.n}</span>
      </p>
    </li>
  );
}

function ForecastCard({
  forecast,
}: {
  forecast: MilestoneForecast;
}): React.JSX.Element {
  const isWeak =
    forecast.status === "weak_signal" || forecast.weeks_of_data < 6;
  const hasRange = forecast.p50_weeks !== null && forecast.p80_weeks !== null;
  // "ok" without a range: no simulated run finished the remaining issues.
  const noEstimate = forecast.status === "ok" && !hasRange;
  const statusLabel = noEstimate
    ? "no estimate"
    : forecast.status.replace(/_/g, " ");
  const badgeClass =
    forecast.status === "ok" && hasRange
      ? "bg-emerald-100 text-emerald-900"
      : forecast.status === "complete"
        ? "bg-sky-100 text-sky-900"
        : forecast.status === "weak_signal"
          ? "bg-amber-100 text-amber-900"
          : "bg-slate-200 text-slate-900";

  return (
    <li className="surface shell-border rounded-lg border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold">{forecast.milestone ?? "Milestone"}</p>
        <span
          className={`rounded px-2 py-0.5 text-xs font-semibold capitalize ${badgeClass}`}
        >
          {statusLabel}
        </span>
      </div>
      {forecast.status === "complete" ? (
        <p className="muted mt-2 text-sm">
          All issues in this milestone are closed.
        </p>
      ) : (
        <>
          <p className="muted mt-2 text-sm">
            Remaining issues: <strong>{forecast.remaining}</strong>
          </p>
          {hasRange ? (
            <p className="mt-1 text-sm">
              Estimated finish:{" "}
              <strong>
                {forecast.p50_weeks}–{forecast.p80_weeks} weeks
              </strong>{" "}
              <span className="muted">(P50–P80)</span>
            </p>
          ) : null}
          {noEstimate ? (
            <p className="mt-1 text-sm">
              Too few issues of this milestone were closed in the last{" "}
              {forecast.weeks_of_data} weeks to estimate a finish.
            </p>
          ) : null}
          {forecast.prob_finish_by_deadline !== null ? (
            <p className="mt-1 text-sm">
              Finish-by-deadline probability:{" "}
              <strong>
                {(forecast.prob_finish_by_deadline * 100).toFixed(0)}%
              </strong>
            </p>
          ) : null}
          <p className="muted mt-1 text-xs">
            Data window: {forecast.weeks_of_data}{" "}
            {forecast.weeks_of_data === 1 ? "week" : "weeks"}
          </p>
          {isWeak ? (
            <p className="mt-2 text-xs text-amber-900">
              Weak signal: fewer than 6 weeks of historical data (
              {forecast.weeks_of_data}/6 weeks). Treat this forecast as
              directional only.
            </p>
          ) : null}
        </>
      )}
    </li>
  );
}

function describeScopeChange(scope: MetricKpi): string {
  const count = scope.value ?? 0;
  const days = metaNumber(scope, "window_days");
  const subject =
    count === 0
      ? "No issues were"
      : count === 1
        ? "1 issue was"
        : `${formatNumber(count)} issues were`;
  const period = days === null ? "" : ` in the last ${days} days`;
  return `${subject} assigned to a milestone${period}.`;
}

function ProgressContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<ProgressPayload>(
    `/api/v1/tenants/${slug}/progress`,
  );
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pendingRetryFocusRef = useRef(false);

  useEffect(() => {
    pendingRetryFocusRef.current = false;
  }, [slug]);

  useEffect(() => {
    if (!pendingRetryFocusRef.current || loading) return;
    pendingRetryFocusRef.current = false;
    // Only when focus was lost with the Retry button.
    if (document.activeElement !== document.body) return;
    if (error) retryButtonRef.current?.focus();
    else headingRef.current?.focus();
  }, [error, loading]);

  function handleRetry(): void {
    pendingRetryFocusRef.current = true;
    reload();
  }

  async function handleExportMarkdown(): Promise<void> {
    if (exporting) return;
    setExporting(true);
    setExportError(null);
    try {
      const response = await fetch(
        apiUrl(`/api/v1/tenants/${slug}/exports/progress.md`),
        { credentials: "include" },
      );
      if (!response.ok) {
        let detail = "";
        try {
          const body = (await response.json()) as { detail?: unknown };
          if (typeof body.detail === "string") detail = body.detail;
        } catch {
          detail = "";
        }
        setExportError(
          detail || `Export failed with status ${response.status}.`,
        );
        return;
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = "progress-report.md";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
    } catch {
      setExportError("Network error: the backend could not be reached.");
    } finally {
      setExporting(false);
    }
  }

  if (loading) return <p role="status">Loading progress…</p>;
  if (error) {
    return (
      <Panel>
        <p role="alert">{error}</p>
        <button
          ref={retryButtonRef}
          type="button"
          onClick={handleRetry}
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
    (metric) =>
      metaBoolean(metric, "hidden") !== true &&
      metric.value !== null &&
      metric.n > 0,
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
      <div className="flex flex-wrap items-center justify-end gap-3">
        {exportError ? (
          <p role="alert" className="text-sm text-red-700">
            {exportError}
          </p>
        ) : null}
        <button
          type="button"
          aria-disabled={exporting}
          onClick={() => void handleExportMarkdown()}
          className="rounded border border-[#7c8aa0] px-4 py-2 text-sm font-medium aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
        >
          {exporting ? "Exporting…" : "Export Markdown"}
        </button>
      </div>
      <RepoReplay key={`${slug}:${data.as_of}`} slug={slug} current={data} />
      <Panel>
        <h2 ref={headingRef} tabIndex={-1} className="text-xl font-semibold">
          Last {data.weeks} weeks (issues and merged PRs)
        </h2>
        <p id="weekly-table-note" className="muted mt-2 text-sm">
          Each weekly value is a count; its sample size n equals that count. All
          bars share one scale.
        </p>
        <div
          className="mt-4 overflow-x-auto"
          data-testid="weekly-table-scroll"
          tabIndex={0}
          role="region"
          aria-label="Weekly progress table"
        >
          <table
            className="w-full text-left text-sm"
            aria-describedby="weekly-table-note"
            data-testid="weekly-progress-table"
          >
            <thead>
              <tr className="border-b border-[var(--border)]">
                <th scope="col" className={WEEK_CELL}>
                  Week starting
                </th>
                <th scope="col" className="py-2 pr-4">
                  Issues opened
                </th>
                <th scope="col" className="py-2 pr-4">
                  Issues closed
                </th>
                <th scope="col" className="py-2 pr-4">
                  PRs merged
                </th>
              </tr>
            </thead>
            <tbody>
              {data.series.map((week) => {
                const weekLabel = formatWeekStart(week.week_start);
                const isIsoDate = weekLabel !== week.week_start;
                return (
                  <tr
                    key={week.week_start}
                    className="border-b border-[var(--border)]"
                  >
                    <td
                      className={`${WEEK_CELL} ${isIsoDate ? "whitespace-nowrap" : "break-all"}`}
                    >
                      <time dateTime={week.week_start} title={week.week_start}>
                        {weekLabel}
                        {isIsoDate ? (
                          <span className="sr-only"> ({week.week_start})</span>
                        ) : null}
                      </time>
                    </td>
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
                );
              })}
            </tbody>
          </table>
        </div>
      </Panel>

      {visibleMilestones.length > 0 ? (
        <Panel>
          <h2 className="text-xl font-semibold">Milestones</h2>
          <ul className="mt-4 grid gap-4 sm:grid-cols-2">
            {visibleMilestones.map((metric) => (
              <MilestoneCard
                key={`${metric.key}-${metaString(metric, "milestone") ?? metric.n}`}
                metric={metric}
              />
            ))}
          </ul>
        </Panel>
      ) : null}

      {data.milestone_forecasts && data.milestone_forecasts.length > 0 ? (
        <Panel>
          <h2 className="text-xl font-semibold">Milestone forecasts</h2>
          <ul className="mt-4 grid gap-4 sm:grid-cols-2">
            {data.milestone_forecasts.map((forecast, index) => (
              <ForecastCard
                key={`${forecast.milestone ?? "milestone"}-${index}`}
                forecast={forecast}
              />
            ))}
          </ul>
        </Panel>
      ) : null}

      {data.throughput_fallback ? (
        <Panel>
          <h2 className="text-xl font-semibold">Weekly throughput</h2>
          <p className="muted mt-3">{data.throughput_fallback.reason}</p>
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
        </Panel>
      ) : null}

      <Panel>
        <h2 className="text-xl font-semibold">Scope change</h2>
        {scopeUnknown ? (
          <p className="muted mt-3" data-testid="scope-change-unknown">
            Unknown — no milestone assignment timestamps are recorded yet, so
            scope change cannot be computed.
          </p>
        ) : (
          <>
            <p className="mt-3">{describeScopeChange(scope)}</p>
            <p className="muted mt-1 text-sm">
              n = {scope.n} {scope.n === 1 ? "issue" : "issues"} with a recorded
              assignment time
            </p>
          </>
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
