import type { DashboardAnalytics } from "@/shared/api/types";
import { AgeBars } from "@/shared/components/charts/AgeBars";
import { PhaseBar } from "@/shared/components/charts/PhaseBar";
import { RankedBars } from "@/shared/components/charts/RankedBars";
import { SizeHistogram } from "@/shared/components/charts/SizeHistogram";
import { TrendLine } from "@/shared/components/charts/TrendLine";
import { WeeklyBars } from "@/shared/components/charts/WeeklyBars";
import { SMALL_SAMPLE } from "@/shared/components/charts/Figure";
import { Badge, type BadgeTone } from "@/shared/components/ui/Badge";
import { Card } from "@/shared/components/ui/Card";
import { ruleName, severityName } from "@/shared/lib/labels";

const TONES: Record<string, BadgeTone> = {
  critical: "danger",
  high: "danger",
  medium: "warning",
  warning: "warning",
  info: "info",
};

/** The day a week starts, in UTC like every time on the page. */
function weekLabel(start: string): string {
  return new Date(start).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

function ChartCard({
  title,
  note,
  wide = false,
  children,
}: {
  title: string;
  note: string;
  wide?: boolean;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <Card className={`min-w-0 !p-4 ${wide ? "lg:col-span-2" : ""}`}>
      <h3 className="text-sm font-semibold">{title}</h3>
      <p className="muted mb-3 text-xs">{note}</p>
      {children}
    </Card>
  );
}

function Section({
  id,
  title,
  children,
}: {
  id: string;
  title: string;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <section id={id} aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="mb-3 text-base font-semibold">
        {title}
      </h2>
      <div className="grid gap-4 lg:grid-cols-2">{children}</div>
    </section>
  );
}

export function FlowSection({
  analytics,
}: {
  analytics: DashboardAnalytics;
}): React.JSX.Element {
  const { weekly, weeks, cycle_time: cycle } = analytics;
  const labels = weekly.map((week) => weekLabel(week.week_start));
  const target = analytics.first_review_target_hours ?? null;
  const shipped = "How many pull requests and issues did we finish each week?";
  const review =
    target === null
      ? "How long do pull requests wait for a first review?"
      : `Are we meeting our first-review agreement of ${target} hours?`;
  const waits = "Where do pull requests wait?";
  return (
    <Section id="flow" title="Flow & cycle time">
      <ChartCard title={shipped} note={`Per week, last ${weeks} weeks`}>
        <WeeklyBars
          name={shipped}
          weeks={labels}
          series={[
            {
              name: "Pull requests merged",
              values: weekly.map((week) => week.prs_merged),
            },
            {
              name: "Issues closed",
              values: weekly.map((week) => week.issues_closed),
            },
          ]}
        />
      </ChartCard>
      <ChartCard
        title={review}
        note="Median hours from opening to the first review by a person"
      >
        <TrendLine
          name={review}
          valueName="Median wait"
          unit="h"
          sampleName="Reviewed pull requests"
          points={weekly.map((week, i) => ({
            label: labels[i],
            value: week.first_review_median_hours,
            n: week.first_review_n,
          }))}
          target={
            target === null ? null : { value: target, label: "Agreement" }
          }
        />
      </ChartCard>
      {cycle ? (
        <ChartCard
          wide
          title={waits}
          note={`Merged in these weeks: ${cycle.n}, of which ${cycle.paired_n} had a review by a person before the merge. Still open: ${cycle.open_n}.`}
        >
          {/* The phases rest on fewer pull requests than the percentiles. */}
          {cycle.n > 0 && cycle.paired_n === 0 ? (
            <p className="muted mb-2 text-xs">
              No pull request had a review by a person before its merge, so the
              two phases have no figures.
            </p>
          ) : cycle.paired_n > 0 && cycle.paired_n < SMALL_SAMPLE ? (
            <p className="mb-2 text-xs">
              <Badge tone="warning">Small sample</Badge>{" "}
              <span className="muted">
                The two phases rest on only {cycle.paired_n}{" "}
                {cycle.paired_n === 1 ? "pull request" : "pull requests"}.
              </span>
            </p>
          ) : null}
          <PhaseBar
            name={waits}
            sample={cycle.n}
            phases={[
              {
                name: "Opened to first review",
                hours: cycle.first_review_wait_p50_hours,
              },
              {
                name: "First review to merge",
                hours: cycle.review_to_merge_p50_hours,
              },
            ]}
            percentiles={{
              p50: cycle.p50_hours,
              p75: cycle.p75_hours,
              p90: cycle.p90_hours,
            }}
          />
        </ChartCard>
      ) : null}
    </Section>
  );
}

export function QualitySection({
  analytics,
}: {
  analytics: DashboardAnalytics;
}): React.JSX.Element {
  const { findings_by_rule: rules, pr_sizes: sizes, open_age: age } = analytics;
  const kinds = "Which findings do we have most?";
  const size = "How large are the merged pull requests?";
  const old = "Is open work getting old?";
  const limit = sizes?.threshold_lines ?? 400;
  const sizeNames: Record<string, string> = {
    under_100: "Under 100 lines",
    from_100_to_399: `100 to ${limit - 1} lines`,
    from_400: `${limit} lines or more`,
  };
  const days = age?.stale_after_days ?? 14;
  return (
    <Section id="quality" title="Quality & aging">
      {rules ? (
        <ChartCard
          title={kinds}
          note="Open and acknowledged findings. Choose a kind to see them."
        >
          <RankedBars
            name={kinds}
            countName="findings"
            items={rules.map((rule) => ({
              key: rule.rule_id,
              label: ruleName(rule.rule_id),
              count: rule.count,
              href: `/findings?rule=${encodeURIComponent(rule.rule_id)}`,
              level: {
                name: severityName(rule.severity),
                tone: TONES[rule.severity] ?? "neutral",
              },
            }))}
          />
        </ChartCard>
      ) : null}
      {sizes ? (
        <ChartCard
          title={size}
          note={`Changed lines per pull request merged in the last ${analytics.weeks} weeks`}
        >
          <SizeHistogram
            name={size}
            countName="Pull requests"
            unknown={sizes.unknown_n}
            buckets={sizes.buckets.map((bucket) => ({
              label: sizeNames[bucket.key] ?? "Other size",
              count: bucket.count,
              warning:
                bucket.key === "from_400" ? "Large pull requests" : undefined,
            }))}
          />
        </ChartCard>
      ) : null}
      {age ? (
        <ChartCard
          wide
          title={old}
          note="Days since the last activity, drafts included"
        >
          <AgeBars
            name={old}
            groups={[
              "Under 7 days",
              `7 to ${days - 1} days`,
              `${days} days or more`,
            ]}
            rows={[
              {
                label: "Pull requests",
                counts: [
                  age.prs.under_7,
                  age.prs.from_7_to_14,
                  age.prs.over_14,
                ],
              },
              {
                label: "Issues",
                counts: [
                  age.issues.under_7,
                  age.issues.from_7_to_14,
                  age.issues.over_14,
                ],
              },
            ]}
          />
        </ChartCard>
      ) : null}
    </Section>
  );
}
