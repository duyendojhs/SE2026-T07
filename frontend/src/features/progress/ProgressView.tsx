"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CardShape, Loading } from "@/shared/components/ui/Loading";
import { apiUrl } from "@/shared/api/http";
import { useKeptApi } from "@/shared/api/useKeptApi";
import type { MetricKpi, ProgressPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { ScrollableTableRegion } from "@/shared/components/ui/ScrollableTableRegion";
import { Button } from "@/shared/components/ui/Button";
import { Panel } from "@/shared/components/ui/Panel";
import { SegmentedControl } from "@/shared/components/ui/SegmentedControl";
import {
  formatDay,
  formatKpiValue,
  formatNumber,
  metaBoolean,
  metaNumber,
  metaString,
} from "@/shared/lib/format";
import { useWeeks, WINDOWS, type Weeks } from "@/shared/lib/useWeeks";
import { BurnUpCard } from "./BurnUpCard";
import { Milestones } from "./Milestones";
import { RepoReplay } from "./RepoReplay";
import { REPLAY_WEEKS } from "./replay";

/** The window the API answers with when it is not asked for one. */
const API_WEEKS = 4;

// Stays put while the table scrolls sideways; the inset shadow is its right edge.
const WEEK_CELL =
  "sticky left-0 bg-[var(--surface)] py-2 pr-2 shadow-[inset_-1px_0_0_var(--border)]";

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

/** Replay is built from four-week answers: the last four weeks of this one. */
function lastFourWeeks(data: ProgressPayload): ProgressPayload {
  const half = REPLAY_WEEKS / 2;
  return data.weeks === half
    ? data
    : { ...data, weeks: half, series: data.series.slice(-half) };
}

function ProgressContent({ slug }: { slug: string }): React.JSX.Element {
  const [weeks, setWeeks] = useWeeks();
  const { data, error, loading, reloading, reload } =
    useKeptApi<ProgressPayload>(
      `/api/v1/tenants/${slug}/progress${weeks === API_WEEKS ? "" : `?weeks=${weeks}`}`,
    );
  // Replay starts over when it is given a new object, so the cut is kept.
  const replayData = useMemo(() => data && lastFourWeeks(data), [data]);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pendingRetryFocusRef = useRef(false);

  useEffect(() => {
    pendingRetryFocusRef.current = false;
  }, [slug]);

  useEffect(() => {
    if (!pendingRetryFocusRef.current || reloading) return;
    pendingRetryFocusRef.current = false;
    // Only when focus was lost with the Retry button.
    if (document.activeElement !== document.body) return;
    if (error) retryButtonRef.current?.focus();
    else headingRef.current?.focus();
  }, [error, reloading]);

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

  if (loading)
    return (
      <Loading label="Loading progress…">
        <CardShape body="h-56" />
        <CardShape body="h-56" />
        <CardShape body="h-56" />
      </Loading>
    );
  const failure = error ? (
    <Panel>
      <p role="alert">
        {data ? `These figures could not be refreshed. ${error}` : error}
      </p>
      <Button
        ref={retryButtonRef}
        type="button"
        onClick={handleRetry}
        className="mt-4"
      >
        Retry
      </Button>
    </Panel>
  ) : null;
  if (!data && failure) return failure;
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
  const forecasts = data.milestone_forecasts ?? [];
  const burnups = data.burnup ?? [];
  const visibleNames = visibleMilestones.map((metric) =>
    metaString(metric, "milestone"),
  );
  const quiet = data.series.every(
    (week) => !week.issues_opened && !week.issues_closed && !week.prs_merged,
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
      <div className="flex flex-wrap items-center gap-3">
        <SegmentedControl
          label="Time window"
          options={WINDOWS.map((value) => ({
            value: String(value),
            label: `${value}w`,
          }))}
          value={String(weeks)}
          onChange={(value) => setWeeks(Number(value) as Weeks)}
        />
        <p aria-live="polite" className="muted text-sm">
          {reloading && data.weeks !== weeks ? "Updating…" : ""}
        </p>
        <div className="ml-auto flex flex-wrap items-center gap-3">
          {exportError ? (
            <p role="alert" className="text-sm text-[var(--danger-text)]">
              {exportError}
            </p>
          ) : null}
          <Button
            type="button"
            aria-disabled={exporting}
            onClick={() => void handleExportMarkdown()}
          >
            {exporting ? "Exporting…" : "Export Markdown"}
          </Button>
        </div>
      </div>
      {failure}
      <BurnUpCard
        burnups={burnups.filter((item) =>
          visibleNames.includes(item.milestone),
        )}
        forecasts={forecasts}
      />
      {visibleMilestones.length > 0 ? (
        <Milestones
          milestones={visibleMilestones}
          forecasts={forecasts}
          burnups={burnups}
        />
      ) : null}
      <Panel>
        <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
          Last {data.weeks} weeks (issues and merged PRs)
        </h2>
        <p id="weekly-table-note" className="muted mt-2 text-sm">
          Issues and pull requests are counts, and their bars share one scale.
          First review is a median of hours; n is how many pull requests it
          rests on.
        </p>
        {quiet ? (
          <p className="mt-2 text-sm">
            No activity is recorded in these weeks.
          </p>
        ) : null}
        <ScrollableTableRegion
          label="Weekly progress table"
          hint="Scroll sideways to see all columns."
          framed={false}
          testId="weekly-table-scroll"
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
                <th scope="col" className="py-2 pr-4">
                  First review (median)
                </th>
              </tr>
            </thead>
            <tbody>
              {data.series.map((week) => {
                const weekLabel = formatDay(week.week_start);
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
                          <span className="sr-only">
                            {" "}
                            ({week.week_start.slice(0, 10)})
                          </span>
                        ) : null}
                      </time>
                    </td>
                    <td className="py-2 pr-4">
                      {weeklyBar(week.issues_opened, "bg-[var(--chart-2)]")}
                    </td>
                    <td className="py-2 pr-4">
                      {weeklyBar(week.issues_closed, "bg-[var(--success)]")}
                    </td>
                    <td className="py-2 pr-4">
                      {weeklyBar(week.prs_merged, "bg-[var(--chart-1)]")}
                    </td>
                    <td className="relative whitespace-nowrap py-2 pr-4 tabular-nums">
                      {week.first_review_n &&
                      typeof week.first_review_median_hours === "number" ? (
                        <>
                          {formatNumber(week.first_review_median_hours)} h{" "}
                          <span className="muted text-xs">
                            (n = {week.first_review_n})
                          </span>
                        </>
                      ) : (
                        <>
                          <span aria-hidden="true">—</span>
                          <span className="sr-only">No review</span>
                        </>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </ScrollableTableRegion>
      </Panel>

      {data.throughput_fallback ? (
        <Panel>
          <h2 className="text-base font-semibold">Weekly throughput</h2>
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
        <h2 className="text-base font-semibold">Scope change</h2>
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

      <RepoReplay
        key={`${slug}:${data.as_of}`}
        slug={slug}
        current={replayData!}
      />
    </div>
  );
}

export function ProgressView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <ProgressContent key={slug} slug={slug} />}
    </RequireTenant>
  );
}
