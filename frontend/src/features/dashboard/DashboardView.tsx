"use client";

import Link from "next/link";
import { useApi } from "@/shared/api/useApi";
import type { DashboardPayload, Finding, MetricKpi } from "@/shared/api/types";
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

const KPI_ORDER: Array<{ key: keyof DashboardPayload["kpis"]; label: string }> =
  [
    { key: "prs_awaiting_review", label: "PRs awaiting review" },
    { key: "stale_issue_count", label: "Stale issues" },
    { key: "milestone_completion", label: "Milestone completion" },
    { key: "review_concentration_hhi", label: "Review concentration (HHI)" },
  ];

function WeakSignalBadge({ metric }: { metric: MetricKpi }): React.JSX.Element {
  return (
    <p className="mt-2 text-xs">
      <span className="rounded bg-amber-100 px-2 py-1 font-semibold text-amber-900">
        Weak signal
      </span>{" "}
      <span className="muted">n = {metric.n}</span>
    </p>
  );
}

function KpiCard({
  label,
  metric,
}: {
  label: string;
  metric: MetricKpi;
}): React.JSX.Element {
  const milestone = metric.key === "milestone_completion";
  const labelMeta = milestone ? metaString(metric, "label") : null;
  const percentMeta = milestone ? metaNumber(metric, "percent") : null;
  const hiddenByMeta =
    milestone &&
    (metaBoolean(metric, "hidden") === true ||
      metric.value === null ||
      labelMeta === "0/0 issues");
  const display =
    hiddenByMeta || metric.value === null
      ? "Data unavailable"
      : percentMeta !== null && metric.unit === "percent"
        ? `${percentMeta.toFixed(1)}%`
        : formatKpiValue(metric);
  return (
    <Panel>
      <p className="muted text-sm">{label}</p>
      <p className="mt-2 text-3xl font-bold" data-testid={`kpi-${metric.key}`}>
        {display}
      </p>
      {milestone && labelMeta && !hiddenByMeta ? (
        <p className="muted mt-1 text-sm">{labelMeta}</p>
      ) : null}
      {isWeakSignal(metric) ? (
        <WeakSignalBadge metric={metric} />
      ) : (
        <p className="muted mt-2 text-xs">n = {metric.n}</p>
      )}
    </Panel>
  );
}

function FindingRow({ finding }: { finding: Finding }): React.JSX.Element {
  const action = finding.action?.trim();
  return (
    <li className="border-t border-[var(--border)] py-3 first:border-t-0">
      <Link
        className="block w-fit max-w-full break-words text-[var(--primary)] underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)]"
        href={`/findings/${finding.id}`}
      >
        {action ? <span className="block font-semibold">{action}</span> : null}
        <span className={`block ${action ? "text-sm" : "font-semibold"}`}>
          {finding.title}
        </span>
      </Link>
      {!action ? (
        <p className="muted mt-1 text-sm">No recommended action available.</p>
      ) : null}
      <p className="muted mt-1 text-sm">
        {finding.severity} · {finding.status} · {finding.rule_id}@v
        {finding.rule_version}
      </p>
    </li>
  );
}

interface RepositorySync {
  id: string;
  full_name: string;
  sync_status: string;
  last_synced_at: string | null;
}

function RepositorySyncStatus({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<RepositorySync[]>(
    `/api/v1/tenants/${slug}/repos`,
  );
  const timestamp = (value: string): string =>
    new Intl.DateTimeFormat("en-US", {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZone: "UTC",
      timeZoneName: "short",
    }).format(new Date(value));

  return (
    <Panel>
      <h2 className="text-xl font-semibold">Repository sync status</h2>
      {loading ? (
        <p role="status" className="muted mt-3">
          Loading repository sync…
        </p>
      ) : error ? (
        <div className="mt-3">
          <p role="alert">{error}</p>
          <button
            type="button"
            onClick={reload}
            className="mt-3 rounded border border-[var(--border)] px-4 py-2"
          >
            Retry repository sync
          </button>
        </div>
      ) : !data ? (
        <p className="muted mt-3">Repository sync data unavailable.</p>
      ) : data.length === 0 ? (
        <p className="muted mt-3">No repositories connected.</p>
      ) : (
        <ul className="mt-3">
          {data.map((repo) => (
            <li
              key={repo.id}
              className="border-t border-[var(--border)] py-3 first:border-t-0"
            >
              <p className="font-semibold break-all">{repo.full_name}</p>
              <p className="muted text-sm">Status: {repo.sync_status}</p>
              <p className="muted text-sm">
                Last synced:{" "}
                {repo.last_synced_at ? (
                  <time dateTime={repo.last_synced_at}>
                    {timestamp(repo.last_synced_at)}
                  </time>
                ) : (
                  "No recorded sync"
                )}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

function DashboardContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, loading, reload } = useApi<DashboardPayload>(
    `/api/v1/tenants/${slug}/dashboard`,
  );

  if (loading) return <p role="status">Loading dashboard…</p>;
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
  if (!data) return <Panel>No dashboard data.</Panel>;

  const milestoneKpi = data.kpis.milestone_completion;
  const milestoneHidden =
    !data.has_milestones || metaBoolean(milestoneKpi, "hidden") === true;
  return (
    <div className="space-y-8">
      <div className="grid gap-4 sm:grid-cols-2">
        {KPI_ORDER.map(({ key, label }) => {
          const metric = data.kpis[key];
          if (key === "milestone_completion" && milestoneHidden) {
            return (
              <Panel key={key}>
                <p className="muted text-sm">{label}</p>
                <p className="mt-2 text-lg font-semibold">
                  No milestones found
                </p>
                <p className="muted mt-2 text-sm">
                  {data.milestone_fallback?.reason ??
                    "No milestones found; showing weekly throughput instead."}
                </p>
                {data.milestone_fallback ? (
                  <p className="mt-2 text-sm">
                    Throughput:{" "}
                    <strong>
                      {formatKpiValue(data.milestone_fallback.metric)}{" "}
                      {data.milestone_fallback.metric.unit}
                    </strong>
                  </p>
                ) : null}
              </Panel>
            );
          }
          return <KpiCard key={key} label={label} metric={metric} />;
        })}
      </div>

      <RepositorySyncStatus slug={slug} />

      <Panel>
        <h2 className="text-xl font-semibold">Recommended actions</h2>
        {data.top_findings.length === 0 ? (
          <p className="muted mt-3">No open findings right now.</p>
        ) : (
          <ul className="mt-3">
            {data.top_findings.slice(0, 3).map((finding) => (
              <FindingRow key={finding.id} finding={finding} />
            ))}
          </ul>
        )}
        <p className="muted mt-4 text-sm">
          As of {data.as_of}. KPIs are team-level only; sample size is{" "}
          {formatNumber(milestoneKpi.n)} for the milestone view.
        </p>
      </Panel>
    </div>
  );
}

export function DashboardView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <DashboardContent slug={slug} />}
    </RequireTenant>
  );
}
