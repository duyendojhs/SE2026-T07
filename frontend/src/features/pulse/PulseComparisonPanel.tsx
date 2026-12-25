"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import type { PerceptionGapPayload } from "@/shared/api/types";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { Notice } from "@/shared/components/ui/Notice";
import {
  describeCyclePace,
  describeReferenceSource,
  evaluatePulseAggregate,
  formatHours,
  formatPulseMean,
  formatWeekShortLabel,
  PULSE_AGGREGATE_MIN_N,
  scoreToHundred,
  surveyMeanToHundred,
  type EvaluatedPulseAggregate,
} from "./aggregate";

const mergedPrs = (count: number): string =>
  `${count} merged ${count === 1 ? "PR" : "PRs"}`;
const reviewsText = (count: number): string =>
  `${count} ${count === 1 ? "review" : "reviews"}`;

function Bar({
  percent,
  fill,
}: {
  percent: number | null;
  fill: string;
}): React.JSX.Element | null {
  if (percent === null) return null;
  return (
    <div
      data-bar
      aria-hidden="true"
      className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--surface-subtle)]"
    >
      <div
        className={`h-full rounded-full ${fill}`}
        style={{ width: `${percent}%` }}
      />
    </div>
  );
}

function SupportComparisonCard({
  aggregate,
  gapData,
  gapLoading,
  gapError,
}: {
  aggregate: EvaluatedPulseAggregate;
  gapData: PerceptionGapPayload | null;
  gapLoading: boolean;
  gapError: string | null;
}): React.JSX.Element {
  const supportAgg =
    aggregate.status === "ready" ? aggregate.questions.support : null;
  const supportMean =
    supportAgg && !supportAgg.suppressed ? supportAgg.mean : null;
  const supportPct =
    supportMean !== null ? surveyMeanToHundred(supportMean) : null;

  const spreadPct =
    gapData?.status === "measured" && gapData.collab_score !== null
      ? scoreToHundred(gapData.collab_score)
      : null;

  return (
    <div className="surface shell-border space-y-3 rounded-xl border p-4">
      <h3 className="text-sm font-semibold">
        1. Does the team feel supported as evenly as reviews are shared?
      </h3>

      {/* Two rows with their own bars: the figures do not share a scale. */}
      <div className="space-y-1.5">
        <p className="text-sm leading-relaxed tabular-nums">
          {supportMean !== null && supportPct !== null ? (
            <>
              Support rating <strong>{supportPct}/100</strong>{" "}
              <span className="muted">
                ({formatPulseMean(supportMean)} / 5; a rating of 1 counts as 0)
              </span>
            </>
          ) : aggregate.status === "suppressed" ||
            (aggregate.status === "ready" && supportAgg?.suppressed) ? (
            <span className="muted">Support rating: hidden for privacy</span>
          ) : (
            <span className="muted">
              Support rating: waiting for at least {PULSE_AGGREGATE_MIN_N}{" "}
              responses
            </span>
          )}
        </p>
        <Bar percent={supportPct} fill="bg-[var(--chart-1)]" />
      </div>
      <div className="space-y-1.5">
        <p className="text-sm leading-relaxed tabular-nums">
          {gapLoading ? (
            <span className="muted">Loading activity signals…</span>
          ) : gapError ? (
            <span className="muted">Review spread unavailable</span>
          ) : spreadPct !== null ? (
            <>
              Review spread <strong>{spreadPct}/100</strong>
            </>
          ) : (
            <span className="muted">
              Review spread: not enough activity yet
            </span>
          )}
        </p>
        <Bar percent={spreadPct} fill="bg-[var(--chart-2-strong)]" />
      </div>
      <p className="muted text-xs leading-relaxed">
        These are not compared: even a perfectly even split cannot reach 100 on
        review spread (two reviewers give 50, four give 75), while the support
        rating can.
      </p>

      {gapData?.status === "insufficient_data" ? (
        <p className="muted text-xs leading-relaxed">
          Need at least {gapData.min_n} merged PRs and {gapData.min_n} reviews
          in the last 21 days to show review spread. Currently counted:{" "}
          {mergedPrs(gapData.merged_prs)} ·{" "}
          {reviewsText(gapData.reviews_counted)}.
        </p>
      ) : null}
    </div>
  );
}

function PaceComparisonCard({
  aggregate,
  gapData,
  gapLoading,
  gapError,
}: {
  aggregate: EvaluatedPulseAggregate;
  gapData: PerceptionGapPayload | null;
  gapLoading: boolean;
  gapError: string | null;
}): React.JSX.Element {
  const satisfactionAgg =
    aggregate.status === "ready" ? aggregate.questions.satisfaction : null;
  const satisfactionMean =
    satisfactionAgg && !satisfactionAgg.suppressed
      ? satisfactionAgg.mean
      : null;

  const ref = gapData ? describeReferenceSource(gapData.target_source) : null;
  const hasCycleHours =
    gapData?.status === "measured" &&
    typeof gapData.median_cycle_hours === "number" &&
    Number.isFinite(gapData.median_cycle_hours) &&
    typeof gapData.target_cycle_hours === "number" &&
    Number.isFinite(gapData.target_cycle_hours);

  return (
    <div className="surface shell-border space-y-2 rounded-xl border p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="text-sm font-semibold">
          2. Does team satisfaction match the recent merge pace?
        </h3>
        {ref && gapData?.status === "measured" ? (
          <Badge tone={ref.kind === "agreement" ? "info" : "neutral"}>
            {ref.badgeText}
          </Badge>
        ) : null}
      </div>

      <p className="text-sm leading-relaxed tabular-nums">
        {satisfactionMean !== null ? (
          <>
            Team satisfaction:{" "}
            <strong>{formatPulseMean(satisfactionMean)} / 5</strong>
          </>
        ) : aggregate.status === "suppressed" ||
          (aggregate.status === "ready" && satisfactionAgg?.suppressed) ? (
          <span className="muted">Team satisfaction: hidden for privacy</span>
        ) : (
          <span className="muted">
            Team satisfaction: waiting for at least {PULSE_AGGREGATE_MIN_N}{" "}
            responses
          </span>
        )}
        {gapLoading ? (
          <>
            {" · "}
            <span className="muted">Loading activity signals…</span>
          </>
        ) : gapError ? (
          <>
            {" · "}
            <span className="muted">Merge pace unavailable</span>
          </>
        ) : hasCycleHours && ref ? (
          <>
            {" · "}
            Median cycle time:{" "}
            <strong>{formatHours(gapData.median_cycle_hours!)}</strong> vs{" "}
            {ref.shortLabel}{" "}
            <strong>{formatHours(gapData.target_cycle_hours!)}</strong>.
          </>
        ) : gapData?.status === "measured" &&
          gapData.flow_score !== null &&
          ref ? (
          <>
            {" · "}
            Cycle pace index vs {ref.shortLabel}:{" "}
            <strong>{scoreToHundred(gapData.flow_score)}/100</strong>.
          </>
        ) : null}
      </p>

      {hasCycleHours && ref ? (
        <p className="muted text-xs leading-relaxed">
          {describeCyclePace(
            gapData.median_cycle_hours!,
            gapData.target_cycle_hours!,
            gapData.target_source,
          )}{" "}
          {ref.kind === "baseline" ? (
            <>
              This 6-week median is a neutral reference, not a goal.{" "}
              <Link
                href="/coaching"
                className="font-medium text-[var(--primary)] underline"
              >
                Set a team agreement in Coaching
              </Link>
              .
            </>
          ) : null}
        </p>
      ) : gapData?.status === "measured" &&
        gapData.flow_score !== null &&
        ref ? (
        <p className="muted text-xs leading-relaxed">
          0 means at or above the {ref.shortLabel}; higher means faster than the{" "}
          {ref.shortLabel}.{" "}
          {ref.kind === "baseline" ? (
            <>
              This 6-week median is a neutral reference, not a goal.{" "}
              <Link
                href="/coaching"
                className="font-medium text-[var(--primary)] underline"
              >
                Set a team agreement in Coaching
              </Link>
              .
            </>
          ) : null}
        </p>
      ) : gapData?.status === "insufficient_data" && ref ? (
        <p className="muted text-xs leading-relaxed">
          Insufficient data: need at least {gapData.min_n} merged PRs and{" "}
          {gapData.min_n} reviews in the last 21 days. Currently counted:{" "}
          {mergedPrs(gapData.merged_prs)} ·{" "}
          {reviewsText(gapData.reviews_counted)} · reference: {ref.shortLabel}.
        </p>
      ) : null}
    </div>
  );
}

function LearningCard({
  aggregate,
}: {
  aggregate: EvaluatedPulseAggregate;
}): React.JSX.Element {
  const learningAgg =
    aggregate.status === "ready" ? aggregate.questions.learning : null;
  const learningMean =
    learningAgg && !learningAgg.suppressed ? learningAgg.mean : null;

  return (
    <div className="surface shell-border flex flex-wrap items-center justify-between gap-4 rounded-xl border p-4">
      <div className="min-w-0 space-y-1">
        <h3 className="text-sm font-semibold">
          3. How much is the team learning and growing?
        </h3>
        <p className="muted text-xs leading-relaxed">
          Survey only — repository activity metadata cannot measure team
          learning directly.
        </p>
      </div>
      <div className="tabular-nums sm:text-right">
        {learningMean !== null && aggregate.status === "ready" ? (
          <>
            <p className="text-xl font-bold leading-tight">
              {formatPulseMean(learningMean)} / 5
            </p>
            <p className="muted text-xs">Team average (1–5)</p>
          </>
        ) : aggregate.status === "suppressed" ||
          (aggregate.status === "ready" && learningAgg?.suppressed) ? (
          <Badge tone="warning">Hidden for privacy</Badge>
        ) : (
          <p className="muted text-sm font-medium">Waiting for 3 responses</p>
        )}
      </div>
    </div>
  );
}

export function PulseComparisonPanel({
  data,
  loading,
  error,
  onRetry,
  gapData,
  gapLoading,
  gapError,
  onRetryGap,
}: {
  data: unknown;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  gapData: PerceptionGapPayload | null;
  gapLoading: boolean;
  gapError: string | null;
  onRetryGap: () => void;
}): React.JSX.Element {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const retryRef = useRef<HTMLButtonElement>(null);
  const pendingFocusRef = useRef(false);
  const gapRetryRef = useRef<HTMLButtonElement>(null);
  const pendingGapFocusRef = useRef(false);

  useEffect(() => {
    if (!pendingGapFocusRef.current || gapLoading) return;
    pendingGapFocusRef.current = false;
    if (document.activeElement !== document.body) return;
    (gapError ? gapRetryRef : headingRef).current?.focus();
  }, [gapError, gapLoading]);

  // The pressed button unmounts while loading. Take focus back afterwards,
  // unless something else (such as the submit result) already has it.
  useEffect(() => {
    if (!pendingFocusRef.current || loading) return;
    pendingFocusRef.current = false;
    if (document.activeElement !== document.body) return;
    (error ? retryRef : headingRef).current?.focus();
  }, [error, loading]);

  function handleRetry(): void {
    pendingFocusRef.current = true;
    onRetry();
  }

  const evaluated = !loading && !error ? evaluatePulseAggregate(data) : null;

  const metaParts: string[] = ["21-day window"];
  if (gapData) {
    metaParts.push(
      mergedPrs(gapData.merged_prs),
      reviewsText(gapData.reviews_counted),
    );
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <h2
            ref={headingRef}
            tabIndex={-1}
            className="text-base font-semibold"
          >
            Does how the team feels match what the data shows?
          </h2>
          <p className="muted max-w-none text-sm">
            Each card answers one question for the team, with survey answers and
            repository activity side by side.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <p className="muted text-xs tabular-nums">{metaParts.join(" · ")}</p>
          {!loading && !error && evaluated && evaluated.status !== "invalid" ? (
            <Button type="button" onClick={handleRetry}>
              Refresh results
            </Button>
          ) : null}
        </div>
      </div>

      {loading ? (
        <p role="status" className="muted text-sm">
          Loading team pulse results…
        </p>
      ) : error ? (
        <Notice role="alert" tone="danger" className="space-y-3">
          <p>Could not load team pulse results right now. Please try again.</p>
          <Button ref={retryRef} type="button" onClick={handleRetry}>
            Retry
          </Button>
        </Notice>
      ) : evaluated?.status === "invalid" ? (
        <Notice role="alert" tone="warning" className="space-y-3">
          <p>
            Team averages cannot be displayed right now because the aggregate
            response failed privacy or format checks.
          </p>
          <Button type="button" onClick={handleRetry}>
            Retry
          </Button>
        </Notice>
      ) : evaluated ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="muted">
              Week of {formatWeekShortLabel(evaluated.weekStart)} · Team
              averages only
            </span>
            {evaluated.status === "ready" ? (
              <Badge tone="info">{evaluated.respondents} respondents</Badge>
            ) : null}
            {evaluated.status === "ready" && evaluated.isSmallSample ? (
              <Badge tone="warning">
                Small sample (3–5 respondents) — directional only
              </Badge>
            ) : null}
          </div>

          {evaluated.status === "empty" ? (
            <Notice role="note">
              <p className="font-semibold">No responses recorded yet</p>
              <p className="muted mt-1 leading-relaxed">
                At least {PULSE_AGGREGATE_MIN_N} responses are required before
                team averages are shown.
              </p>
            </Notice>
          ) : null}

          {evaluated.status === "suppressed" ? (
            <Notice role="note" tone="warning">
              <p className="font-semibold">Results hidden for privacy</p>
              <p className="mt-1 leading-relaxed">
                {evaluated.belowFloor
                  ? `Fewer than ${PULSE_AGGREGATE_MIN_N} responses have been submitted for this week. Exact counts below ${PULSE_AGGREGATE_MIN_N} and team averages are hidden until at least ${PULSE_AGGREGATE_MIN_N} teammates respond.`
                  : "Team averages for this week are hidden for privacy."}
              </p>
            </Notice>
          ) : null}

          {gapError ? (
            <Notice role="alert" tone="danger" className="space-y-2">
              <p>Could not load recent team activity right now.</p>
              <Button
                ref={gapRetryRef}
                type="button"
                onClick={() => {
                  pendingGapFocusRef.current = true;
                  onRetryGap();
                }}
              >
                Retry activity
              </Button>
            </Notice>
          ) : null}

          <div className="space-y-3">
            <SupportComparisonCard
              aggregate={evaluated}
              gapData={gapData}
              gapLoading={gapLoading}
              gapError={gapError}
            />
            <PaceComparisonCard
              aggregate={evaluated}
              gapData={gapData}
              gapLoading={gapLoading}
              gapError={gapError}
            />
            <LearningCard aggregate={evaluated} />
          </div>

          <p className="muted text-xs leading-relaxed">
            Only team-level averages are shown (scale 1–5). Individual answers
            and member identities are never displayed.
          </p>
        </div>
      ) : null}
    </Card>
  );
}
