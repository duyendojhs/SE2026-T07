"use client";

import { useEffect, useRef } from "react";
import { Figure } from "@/shared/components/charts/Figure";
import { Marks } from "@/shared/components/charts/Marks";
import {
  linePaths,
  plotPoints,
  slotCentre,
} from "@/shared/components/charts/scale";
import { WeekPlot } from "@/shared/components/charts/WeekPlot";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { EmptyState } from "@/shared/components/ui/EmptyState";
import {
  formatPulseMean,
  PULSE_AGGREGATE_MIN_N,
  type PulseTrendWeek,
} from "./aggregate";

const SERIES = [
  {
    key: "satisfaction" as const,
    label: "Overall satisfaction",
    stroke: "var(--chart-1)",
    dash: undefined,
    dotClass: "h-2.5 w-2.5 rounded-full bg-[var(--chart-1)]",
  },
  {
    key: "learning" as const,
    label: "Learning & growth",
    stroke: "var(--chart-2-strong)",
    dash: "5 3",
    dotClass: "h-2 w-2 rotate-45 bg-[var(--chart-2-strong)]",
  },
  {
    key: "support" as const,
    label: "Support & collaboration",
    stroke: "var(--success)",
    dash: undefined,
    dotClass:
      "h-2.5 w-2.5 rounded-full border-2 border-[var(--success)] bg-[var(--surface)]",
  },
] as const;

/** Survey answers run from 1 to 5, so the value axis does too. */
function plotMeans(
  weeks: PulseTrendWeek[],
  key: (typeof SERIES)[number]["key"],
) {
  return plotPoints(
    weeks.map((week) => {
      const value = week.means[key];
      return value === null ? null : value - 1;
    }),
    4,
  );
}

export function PulseTrendPanel({
  weeks,
  loading,
  onRetry,
}: {
  weeks: PulseTrendWeek[];
  loading: boolean;
  onRetry: () => void;
}): React.JSX.Element {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const retryRef = useRef<HTMLButtonElement>(null);
  const pendingFocusRef = useRef(false);

  // The pressed button unmounts while loading, so give focus back afterwards.
  useEffect(() => {
    if (!pendingFocusRef.current || loading) return;
    pendingFocusRef.current = false;
    if (document.activeElement !== document.body) return;
    (retryRef.current ?? headingRef.current)?.focus();
  }, [loading]);

  const readyWeeks = weeks.filter((week) => week.status === "ready");
  const hasSmallSample = readyWeeks.some((week) => week.isSmallSample);
  const hasSuppressed = weeks.some((week) => week.status === "suppressed");
  const hasFailed = weeks.some((week) => week.status === "unavailable");

  const retryButton = (
    <Button
      ref={retryRef}
      type="button"
      onClick={() => {
        pendingFocusRef.current = true;
        onRetry();
      }}
    >
      Retry earlier weeks
    </Button>
  );

  return (
    <Card className="space-y-4">
      <div className="space-y-1">
        <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
          Weekly pulse trend
        </h2>
        <p className="muted text-xs">
          Last {weeks.length > 0 ? weeks.length : 6} team weeks (scale 1–5).
        </p>
      </div>

      {loading ? (
        <p role="status" className="muted text-sm">
          Loading weekly trend…
        </p>
      ) : weeks.length === 0 ? (
        // No current week to build from. The card above has the error and retry.
        <EmptyState title="The trend could not be loaded">
          Use Retry in the team results above.
        </EmptyState>
      ) : readyWeeks.length < 2 && hasFailed ? (
        <EmptyState
          title="Earlier weeks could not be loaded"
          action={retryButton}
        >
          The trend needs at least 2 weeks with {PULSE_AGGREGATE_MIN_N} or more
          responses, and not every earlier week could be checked.
          {hasSuppressed ? (
            <> Weeks hidden for privacy are not shown in the trend.</>
          ) : null}
        </EmptyState>
      ) : readyWeeks.length < 2 ? (
        <EmptyState title="Requires at least 2 weeks of team results">
          {readyWeeks.length === 1 ? (
            <>
              Currently 1 week has {PULSE_AGGREGATE_MIN_N} or more responses (
              {readyWeeks[0].label}, {readyWeeks[0].respondents} respondents).
              Trend lines appear once a second week meets the minimum.
            </>
          ) : (
            <>
              Trend lines appear once at least 2 weeks have{" "}
              {PULSE_AGGREGATE_MIN_N} or more responses.
            </>
          )}
          {hasSuppressed ? (
            <> Weeks hidden for privacy are not shown in the trend.</>
          ) : null}
        </EmptyState>
      ) : (
        <div className="space-y-3">
          {hasFailed ? (
            <div className="flex flex-wrap items-center gap-3">
              <p className="text-sm">Some earlier weeks could not be loaded.</p>
              {retryButton}
            </div>
          ) : null}
          {hasSmallSample ? (
            <p className="text-xs">
              <Badge tone="warning">Small sample (3–5 respondents)</Badge>{" "}
              <span className="muted">on some weeks — directional only</span>
            </p>
          ) : null}

          <Figure
            name="Weekly pulse trend"
            table={{
              columns: [
                "Week",
                "Status",
                "Overall satisfaction",
                "Learning & growth",
                "Support & collaboration",
              ],
              rows: weeks.map((week) => {
                if (week.status !== "ready") {
                  const reason = week.gapReason ?? "Data unavailable";
                  return [week.label, reason, "—", "—", "—"];
                }
                return [
                  week.label,
                  `${week.respondents} respondents`,
                  ...SERIES.map((series) => {
                    const value = week.means[series.key];
                    return value === null
                      ? "Hidden for privacy"
                      : `${formatPulseMean(value)} / 5`;
                  }),
                ];
              }),
            }}
          >
            <ul
              aria-label="Lines"
              className="muted mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs"
            >
              {SERIES.map((series) => (
                <li key={series.key} className="flex items-center gap-1.5">
                  <span
                    aria-hidden="true"
                    className="relative flex w-6 items-center justify-center"
                  >
                    <svg width="24" height="12">
                      <line
                        x1="0"
                        y1="6"
                        x2="24"
                        y2="6"
                        stroke={series.stroke}
                        strokeWidth="2"
                        strokeDasharray={series.dash}
                      />
                    </svg>
                    <span className={`absolute ${series.dotClass}`} />
                  </span>
                  {series.label}
                </li>
              ))}
            </ul>
            <WeekPlot labels={weeks.map((week) => week.label)} min={1} max={5}>
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-0"
              >
                {weeks.map((week, index) =>
                  week.status !== "ready" ? (
                    <span
                      key={week.weekStart}
                      data-testid="trend-gap"
                      className="absolute inset-y-0 border-x border-dashed border-[var(--border)] bg-[var(--surface-subtle)]/70"
                      style={{
                        left: `${(index * 100) / weeks.length}%`,
                        width: `${100 / weeks.length}%`,
                      }}
                    />
                  ) : null,
                )}
              </div>
              <Marks
                band
                name="Weekly pulse trend, by week"
                marks={weeks.map((week, index) => ({
                  key: week.weekStart,
                  box: {
                    left: `${(index * 100) / weeks.length}%`,
                    width: `${100 / weeks.length}%`,
                    height: "100%",
                  },
                  anchor: slotCentre(index, weeks.length),
                  lines:
                    week.status === "ready"
                      ? [
                          week.label,
                          `${week.respondents} respondents`,
                          ...SERIES.map((series) => {
                            const value = week.means[series.key];
                            return value === null
                              ? `${series.label}: hidden for privacy`
                              : `${series.label}: ${formatPulseMean(value)} / 5`;
                          }),
                        ]
                      : [week.label, week.gapReason ?? "Data unavailable"],
                }))}
              />
              <div className="pointer-events-none absolute inset-0">
                <svg
                  aria-hidden="true"
                  className="absolute inset-0 h-full w-full overflow-visible"
                  viewBox="0 0 100 100"
                  preserveAspectRatio="none"
                >
                  {SERIES.map((series) => {
                    const plotted = plotMeans(weeks, series.key);
                    return linePaths(plotted).map((d) => (
                      <path
                        key={`${series.key}-${d}`}
                        data-testid={`pulse-trend-line-${series.key}`}
                        d={d}
                        fill="none"
                        stroke={series.stroke}
                        strokeWidth="2"
                        strokeDasharray={series.dash}
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        vectorEffect="non-scaling-stroke"
                      />
                    ));
                  })}
                </svg>
                {SERIES.map((series) => {
                  const plotted = plotMeans(weeks, series.key);
                  return plotted.map((point, index) =>
                    point ? (
                      <span
                        key={`${series.key}-${weeks[index].weekStart}`}
                        aria-hidden="true"
                        className={`absolute -translate-x-1/2 -translate-y-1/2 ${series.dotClass}`}
                        style={{ left: `${point.x}%`, top: `${point.y}%` }}
                      />
                    ) : null,
                  );
                })}
              </div>
            </WeekPlot>
          </Figure>

          <p className="muted text-xs leading-relaxed">
            Shaded gaps mark weeks with no usable average (including weeks with
            fewer than {PULSE_AGGREGATE_MIN_N} responses) — never zero.
          </p>
        </div>
      )}
    </Card>
  );
}
