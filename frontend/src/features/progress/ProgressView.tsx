"use client";

import { useApi } from "@/shared/api/useApi";
import type { MetricKpi, ProgressPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { buildRepoReplay, replayBoundary, REPLAY_WEEKS } from "./replay";
import {
  formatKpiValue,
  formatNumber,
  isWeakSignal,
  metaBoolean,
  metaNumber,
  metaString,
} from "@/shared/lib/format";

function formatWeekStart(value: string): string {
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(value);
  return match ? match[1] : value;
}

function RepoReplayPanel({
  current,
  historical,
  historicalError,
  invalidHistory,
}: {
  current: ProgressPayload;
  historical: ProgressPayload | null;
  historicalError: string | null;
  invalidHistory: boolean;
}): React.JSX.Element {
  const replay = historical ? buildRepoReplay(historical, current) : null;
  const replayMax = replay?.maxActivity ?? 0;

  return (
    <Panel>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold">Repo Replay</h2>
          <p className="muted mt-2 max-w-2xl text-sm">
            Eight weeks of team activity reconstructed from Progress metadata.
            This view never reads source code, diffs, or patches.
          </p>
        </div>
        <span className="rounded-full bg-[var(--primary-soft)] px-3 py-1 text-xs font-semibold text-[var(--primary)]">
          Metadata only
        </span>
      </div>
      {historicalError || invalidHistory ? (
        <p
          className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950"
          role="status"
        >
          {invalidHistory
            ? "Earlier weeks were incomplete or invalid. The eight-week replay is unavailable."
            : "Earlier weeks could not be loaded. The eight-week replay is unavailable."}
        </p>
      ) : null}
      {!historicalError && !invalidHistory && replay ? (
        <div className="mt-4 overflow-x-auto" data-testid="replay-table-scroll">
          <table
            className="w-full min-w-[42rem] text-left text-sm"
            aria-label={`Repo Replay for the latest ${REPLAY_WEEKS} weeks`}
          >
            <caption className="sr-only">
              Repo Replay for the latest {REPLAY_WEEKS} weeks, as of{" "}
              {replay.asOf}
            </caption>
            <thead>
              <tr className="border-b border-[var(--border)]">
                <th scope="col" className="whitespace-nowrap py-2 pr-4">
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
              {replay.weeks.map((week) => {
                const weekLabel = formatWeekStart(week.weekStart);
                const isIsoDate = weekLabel !== week.weekStart;
                const bar = (count: number, color: string) => (
                  <div className="min-w-24">
                    <span>{count}</span>
                    <div
                      className="mt-1 h-2 rounded bg-[var(--border)]"
                      aria-hidden="true"
                    >
                      <div
                        className={`h-2 rounded ${color}`}
                        style={{
                          width: `${replayMax > 0 ? (count / replayMax) * 100 : 0}%`,
                        }}
                      />
                    </div>
                  </div>
                );
                return (
                  <tr
                    key={week.weekStart}
                    className="border-b border-[var(--border)]"
                  >
                    <th
                      scope="row"
                      className={`py-2 pr-4 font-normal ${isIsoDate ? "whitespace-nowrap" : "break-all"}`}
                    >
                      <time dateTime={week.weekStart} title={week.weekStart}>
                        {weekLabel}
                        {isIsoDate ? (
                          <span className="sr-only"> ({week.weekStart})</span>
                        ) : null}
                      </time>
                    </th>
                    <td className="py-2 pr-4">
                      {bar(week.issuesOpened, "bg-sky-700")}
                    </td>
                    <td className="py-2 pr-4">
                      {bar(week.issuesClosed, "bg-emerald-700")}
                    </td>
                    <td className="py-2 pr-4">
                      {bar(week.prsMerged, "bg-violet-700")}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      <p className="muted mt-3 text-xs">
        Counts are team-level metadata from the existing Progress API. Bars
        share one scale; the numbers remain the source of truth.
      </p>
    </Panel>
  );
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

function ProgressContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<ProgressPayload>(
    `/api/v1/tenants/${slug}/progress`,
  );
  const historicalAsOf = data ? replayBoundary(data) : null;
  const historicalApi = useApi<ProgressPayload>(
    data && historicalAsOf
      ? `/api/v1/tenants/${slug}/progress?as_of=${encodeURIComponent(historicalAsOf)}`
      : null,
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
      {historicalApi.loading ? (
        <Panel>
          <h2 className="text-xl font-semibold">Repo Replay</h2>
          <p role="status" className="muted mt-3 text-sm">
            Loading the eight-week metadata timeline…
          </p>
        </Panel>
      ) : (
        <RepoReplayPanel
          current={data}
          historical={historicalApi.data}
          historicalError={historicalApi.error}
          invalidHistory={Boolean(
            historicalApi.data && !buildRepoReplay(historicalApi.data, data),
          )}
        />
      )}
      <Panel>
        <h2 className="text-xl font-semibold">
          Last {data.weeks} weeks (issues and merged PRs)
        </h2>
        <p id="weekly-table-note" className="muted mt-2 text-sm">
          Each weekly value is a count; its sample size n equals that count. All
          bars share one scale.
        </p>
        <div className="mt-4 overflow-x-auto" data-testid="weekly-table-scroll">
          <table
            className="w-full text-left text-sm"
            aria-describedby="weekly-table-note"
            data-testid="weekly-progress-table"
          >
            <thead>
              <tr className="border-b border-[var(--border)]">
                <th scope="col" className="whitespace-nowrap py-2 pr-4">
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
                      className={`py-2 pr-4 ${isIsoDate ? "whitespace-nowrap" : "break-all"}`}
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
