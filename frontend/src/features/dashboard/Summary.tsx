import Link from "next/link";
import type { DashboardPayload, MetricKpi } from "@/shared/api/types";
import { Badge } from "@/shared/components/ui/Badge";
import { Card } from "@/shared/components/ui/Card";
import {
  formatKpiValue,
  isWeakSignal,
  metaBoolean,
  metaNumber,
  metaString,
} from "@/shared/lib/format";
import { kpiSample } from "@/shared/lib/labels";

const KPI_ORDER: Array<{ key: keyof DashboardPayload["kpis"]; label: string }> =
  [
    { key: "prs_awaiting_review", label: "PRs awaiting review" },
    { key: "stale_issue_count", label: "Stale issues" },
    { key: "milestone_completion", label: "Milestone completion" },
    { key: "review_concentration_hhi", label: "Review concentration (HHI)" },
  ];

// What the backend computes: app/metrics/service.py and snapshot.py.
function kpiHelp(metric: MetricKpi): string | null {
  switch (metric.key) {
    case "prs_awaiting_review":
      return "Open, non-draft pull requests that no person has reviewed yet.";
    case "stale_issue_count": {
      const days = metaNumber(metric, "stale_after_days");
      const span =
        days === null
          ? "no recent comment"
          : `no comment for ${days} days or more`;
      return `Open issues with ${span}, counting from when they were opened.`;
    }
    case "milestone_completion": {
      const name = metaString(metric, "milestone");
      return `Closed issues out of all issues in ${name ? `the milestone ${name}` : "the milestone"}.`;
    }
    case "review_concentration_hhi":
      return "1 means one person did every review; the lower the value, the more evenly reviews are shared.";
    default:
      return null;
  }
}

function Figure({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <Card className="h-full !p-4">
      <p className="muted text-sm">{label}</p>
      {children}
    </Card>
  );
}

const VALUE = "mt-1 text-2xl font-bold tabular-nums";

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
    metric.key === "review_concentration_hhi" && metric.value === null
      ? "No reviews yet"
      : hiddenByMeta || metric.value === null
        ? "Data unavailable"
        : percentMeta !== null && metric.unit === "percent"
          ? `${percentMeta.toFixed(1)}%`
          : formatKpiValue(metric);
  return (
    <Figure label={label}>
      <p className={VALUE} data-testid={`kpi-${metric.key}`}>
        {display}
      </p>
      {milestone && labelMeta && !hiddenByMeta ? (
        <p className="muted text-sm">{labelMeta}</p>
      ) : null}
      <p className="muted mt-1 text-xs">
        {isWeakSignal(metric) ? (
          <Badge tone="warning">Weak signal</Badge>
        ) : null}{" "}
        {kpiSample(metric.key, metric.n)}
      </p>
      <details className="muted mt-2 text-xs">
        <summary className="min-h-6 cursor-pointer py-1">
          What it counts<span className="sr-only"> for {label}</span>
        </summary>
        <p className="[overflow-wrap:anywhere]">{kpiHelp(metric)}</p>
      </details>
    </Figure>
  );
}

function NoMilestone({ data }: { data: DashboardPayload }): React.JSX.Element {
  const fallback = data.milestone_fallback;
  return (
    <Figure label="Milestone completion">
      <p className="mt-1 text-lg font-semibold">No milestones found</p>
      <p className="muted mt-1 break-words text-sm [overflow-wrap:anywhere]">
        {fallback?.reason ??
          "No milestones found; showing weekly throughput instead."}
      </p>
      {fallback ? (
        <>
          <p className="mt-2 text-sm">
            Throughput:{" "}
            <strong>
              {formatKpiValue(fallback.metric)} {fallback.metric.unit}
            </strong>
          </p>
          <p className="muted mt-1 text-xs">
            Pull requests merged in the last 7 days.
          </p>
        </>
      ) : null}
    </Figure>
  );
}

/** Totals of the window, and who shares. Never who does not. */
function Activity({ data }: { data: DashboardPayload }): React.JSX.Element {
  const analytics = data.analytics;
  if (!analytics) {
    return (
      <Card className="!p-4">
        <p className="muted text-sm">Activity figures are not available yet.</p>
      </Card>
    );
  }
  const { totals, weeks, weekly, members } = analytics;
  const latest = weekly[weekly.length - 1];
  const everyone =
    members !== undefined &&
    members.active_n > 0 &&
    members.activity_consent_n === members.active_n;
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <Figure label={`Merged pull requests (${weeks}w)`}>
        <p className={VALUE} data-testid="total-prs-merged">
          {totals.prs_merged}
        </p>
        {latest ? (
          <p className="muted text-xs">{latest.prs_merged} in the last week</p>
        ) : null}
      </Figure>
      <Figure label={`Closed issues (${weeks}w)`}>
        <p className={VALUE} data-testid="total-issues-closed">
          {totals.issues_closed}
        </p>
        <p className="muted text-xs">
          {totals.issues_opened} opened in the same weeks
        </p>
      </Figure>
      {members ? (
        <Figure label="Members sharing activity">
          <p className={VALUE} data-testid="members-sharing">
            {members.activity_consent_n} / {members.active_n}
          </p>
          <p className="text-xs">
            {everyone ? (
              <span className="text-[var(--success-text)]">
                All members share their activity
              </span>
            ) : (
              <Link
                href="/settings/consents"
                className="inline-flex min-h-6 items-center text-[var(--primary)] underline"
              >
                Consents
              </Link>
            )}
          </p>
        </Figure>
      ) : null}
    </div>
  );
}

export function ActivitySummary({
  data,
}: {
  data: DashboardPayload;
}): React.JSX.Element {
  const milestoneHidden =
    !data.has_milestones ||
    metaBoolean(data.kpis.milestone_completion, "hidden") === true;
  return (
    <section id="activity-summary" aria-labelledby="activity-title">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="activity-title" className="text-base font-semibold">
          Activity summary
        </h2>
        <p className="muted text-xs">
          Team-level figures only, no personal scores
        </p>
      </div>
      <Activity data={data} />
      <div className="mt-4 grid grid-cols-1 gap-4 min-[360px]:grid-cols-2 lg:grid-cols-4">
        {KPI_ORDER.map(({ key, label }) => (
          <div key={key} className="min-w-0">
            {key === "milestone_completion" && milestoneHidden ? (
              <NoMilestone data={data} />
            ) : (
              <KpiCard label={label} metric={data.kpis[key]} />
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
