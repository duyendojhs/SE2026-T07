import type { MilestoneForecast } from "@/shared/api/types";
import { Badge, type BadgeTone } from "@/shared/components/ui/Badge";

/** Fewer weeks of history than this give no range (backend forecast rule). */
export const MIN_WEEKS = 6;

/** The range to draw or to quote, when the history supports one. */
export function forecastRange(
  forecast: MilestoneForecast | undefined,
): { p50Weeks: number; p80Weeks: number } | null {
  if (
    !forecast ||
    forecast.status !== "ok" ||
    forecast.weeks_of_data < MIN_WEEKS ||
    forecast.p50_weeks === null ||
    forecast.p80_weeks === null
  ) {
    return null;
  }
  return { p50Weeks: forecast.p50_weeks, p80Weeks: forecast.p80_weeks };
}

const isShort = (forecast: MilestoneForecast): boolean =>
  forecast.status === "weak_signal" || forecast.weeks_of_data < MIN_WEEKS;

/** Why there is no range, in the reader's words. */
export function noRangeReason(forecast: MilestoneForecast | undefined): string {
  if (!forecast || forecast.status === "not_applicable") {
    return "No forecast yet.";
  }
  if (forecast.status === "complete") {
    return "All issues in this milestone are closed.";
  }
  if (isShort(forecast)) {
    return `No forecast range yet: ${forecast.weeks_of_data} of the ${MIN_WEEKS} weeks of history it needs.`;
  }
  return `Too few issues of this milestone were closed in the last ${forecast.weeks_of_data} weeks to estimate a finish.`;
}

export function ForecastSummary({
  forecast,
}: {
  forecast: MilestoneForecast;
}): React.JSX.Element {
  const range = forecastRange(forecast);
  const complete = forecast.status === "complete";
  const short = !complete && isShort(forecast);
  const badge: { text: string; tone: BadgeTone } = complete
    ? { text: "Complete", tone: "info" }
    : short
      ? { text: "Weak signal", tone: "warning" }
      : forecast.status === "ok"
        ? { text: "No estimate", tone: "neutral" }
        : { text: "Not applicable", tone: "neutral" };

  return (
    <div className="min-w-0 text-sm">
      {/* A range speaks for itself; a badge only says why there is none. */}
      {range ? (
        <p>
          <strong className="text-base">
            {range.p50Weeks}–{range.p80Weeks} weeks
          </strong>{" "}
          <span className="muted">to finish (P50–P80)</span>
        </p>
      ) : (
        <Badge tone={badge.tone}>{badge.text}</Badge>
      )}
      {complete ? (
        <p className="muted mt-1">{noRangeReason(forecast)}</p>
      ) : (
        <>
          <p className="muted mt-1">
            Remaining issues: <strong>{forecast.remaining}</strong>
          </p>
          {range ? null : <p>{noRangeReason(forecast)}</p>}
          {forecast.status === "ok" &&
          !short &&
          forecast.prob_finish_by_deadline !== null ? (
            <p>
              Finish-by-deadline probability:{" "}
              <strong>
                {(forecast.prob_finish_by_deadline * 100).toFixed(0)}%
              </strong>
            </p>
          ) : null}
          <p className="muted text-xs">
            Data window: {forecast.weeks_of_data}{" "}
            {forecast.weeks_of_data === 1 ? "week" : "weeks"}
          </p>
        </>
      )}
    </div>
  );
}
