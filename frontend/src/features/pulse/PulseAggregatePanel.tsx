"use client";

import { useEffect, useRef } from "react";
import { Panel } from "@/shared/components/ui/Panel";
import {
  evaluatePulseAggregate,
  formatPulseMean,
  PULSE_AGGREGATE_MIN_N,
  PULSE_QUESTIONS,
} from "./aggregate";
import { Button } from "@/shared/components/ui/Button";
import { Badge } from "@/shared/components/ui/Badge";
import { Notice } from "@/shared/components/ui/Notice";

export function PulseAggregatePanel({
  data,
  loading,
  error,
  onRetry,
}: {
  data: unknown;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}): React.JSX.Element {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const retryRef = useRef<HTMLButtonElement>(null);
  const pendingFocusRef = useRef(false);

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

  const heading = (
    <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
      Team results
    </h2>
  );

  if (loading) {
    return (
      <Panel>
        <div className="space-y-2">
          {heading}
          <p role="status" className="muted text-sm">
            Loading team pulse results…
          </p>
        </div>
      </Panel>
    );
  }

  if (error) {
    return (
      <Panel>
        <div className="space-y-3">
          {heading}
          <p role="alert" className="text-sm text-[var(--danger-text)]">
            Could not load team pulse results right now. Please try again.
          </p>
          <Button ref={retryRef} type="button" onClick={handleRetry}>
            Retry
          </Button>
        </div>
      </Panel>
    );
  }

  const evaluated = evaluatePulseAggregate(data);

  if (evaluated.status === "invalid") {
    return (
      <Panel>
        <div className="space-y-3">
          {heading}
          <p role="alert" className="text-sm text-[var(--warning-text)]">
            Team averages cannot be displayed right now because the aggregate
            response failed privacy or format checks.
          </p>
          <Button type="button" onClick={handleRetry}>
            Retry
          </Button>
        </div>
      </Panel>
    );
  }

  return (
    <Panel>
      <div className="space-y-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div className="space-y-1">
            {heading}
            <p className="muted text-xs">
              Week of {evaluated.weekStart} (assigned by server) · Aggregate
              only
            </p>
          </div>
          <Button type="button" onClick={handleRetry}>
            Refresh results
          </Button>
        </div>

        {evaluated.status === "empty" && (
          <Notice role="note">
            <p className="font-semibold">No responses recorded yet</p>
            <p className="muted mt-1 leading-relaxed">
              At least {PULSE_AGGREGATE_MIN_N} responses are required before
              team averages are shown.
            </p>
          </Notice>
        )}

        {evaluated.status === "suppressed" && (
          <Notice role="note" tone="warning">
            <p className="font-semibold">Results hidden for privacy</p>
            <p className="mt-1 leading-relaxed">
              {evaluated.belowFloor
                ? `Fewer than ${PULSE_AGGREGATE_MIN_N} responses have been submitted for this week. Exact counts below ${PULSE_AGGREGATE_MIN_N} and team averages are hidden until at least ${PULSE_AGGREGATE_MIN_N} teammates respond.`
                : "Team averages for this week are hidden for privacy."}
            </p>
          </Notice>
        )}

        {evaluated.status === "ready" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span className="inline-block rounded bg-[var(--primary-soft)] px-2.5 py-1 text-xs font-semibold text-[var(--primary)]">
                {evaluated.respondents} respondents
              </span>
              {evaluated.isSmallSample && (
                <Badge tone="warning">
                  Small sample (3–5 respondents) — directional only
                </Badge>
              )}
            </div>

            <ul className="space-y-4">
              {PULSE_QUESTIONS.map((question) => {
                const agg = evaluated.questions[question.key];
                const barWidth =
                  agg.mean !== null ? `${(agg.mean / 5) * 100}%` : "0%";
                return (
                  <li
                    key={question.key}
                    className="space-y-2 rounded-lg border border-[var(--border)] p-4"
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <span className="text-sm font-semibold">
                        {question.title}
                      </span>
                      {agg.suppressed || agg.mean === null ? (
                        <Badge tone="warning">Hidden for privacy</Badge>
                      ) : (
                        <span className="text-sm font-semibold text-[var(--primary)]">
                          {formatPulseMean(agg.mean)} / 5
                        </span>
                      )}
                    </div>
                    {agg.suppressed || agg.mean === null ? (
                      <p className="muted text-xs">
                        Team average is unavailable or suppressed for this
                        question.
                      </p>
                    ) : (
                      <div
                        className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--surface-subtle)]"
                        aria-hidden="true"
                      >
                        <div
                          className="h-full rounded-full bg-[var(--primary)]"
                          style={{ width: barWidth }}
                        />
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>

            <p className="muted text-xs leading-relaxed">
              Only team-level averages are shown (scale 1–5). Individual answers
              and member identities are never displayed or linked to code
              activity.
            </p>
          </div>
        )}
      </div>
    </Panel>
  );
}
