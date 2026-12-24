"use client";

import { useRef, useState } from "react";
import { apiPost } from "@/shared/api/http";
import { useApi } from "@/shared/api/useApi";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

interface Repository {
  id: string;
  full_name: string;
}
interface MetricSummary {
  baseline: {
    median: number | null;
    p025: number | null;
    p975: number | null;
    n: number;
  };
  scenario: {
    median: number | null;
    p025: number | null;
    p975: number | null;
    n: number;
  };
  paired_delta: {
    median: number | null;
    p025: number | null;
    p975: number | null;
    n: number;
  };
  interval_kind: string;
  calibrated_prediction_interval: boolean;
}
interface ScenarioResult {
  status: "available" | "unavailable";
  reason?: string;
  message?: string;
  metrics?: Record<string, MetricSummary>;
  counts?: Record<string, number>;
  limitations?: string[];
}
interface BacktestResult {
  status: string;
  holdout?: {
    metric_results?: Record<
      string,
      {
        errors: {
          mae: number | null;
          mape_pct: number | null;
          zero_actual_n: number;
        } | null;
        evaluation_sample_n: number;
      }
    >;
  };
}

const METRIC_LABELS: Record<string, string> = {
  weekly_pr_throughput_mean: "Weekly merged PR throughput",
  work_in_progress_mean: "Weekly work in progress",
  median_first_review_latency_hours: "Median first review latency (hours)",
  median_pr_cycle_time_hours: "Median PR cycle time (hours)",
  reviewed_within_24h_pct: "Reviewed within 24 hours (%)",
};

function ComparisonChart({
  label,
  metric,
}: {
  label: string;
  metric: MetricSummary;
}): React.JSX.Element {
  const values = [
    metric.baseline.p025,
    metric.baseline.median,
    metric.baseline.p975,
    metric.scenario.p025,
    metric.scenario.median,
    metric.scenario.p975,
  ].filter((value): value is number => value !== null);
  const maxValue = Math.max(1, ...values);
  const x = (value: number | null): number =>
    32 + (428 * Math.max(0, value ?? 0)) / maxValue;

  return (
    <figure className="rounded border p-3">
      <figcaption className="font-semibold">{label}</figcaption>
      <svg
        className="mt-2 h-24 w-full overflow-visible"
        viewBox="0 0 480 96"
        role="img"
        aria-label={`${label}: baseline and 24-hour scenario conditional simulation medians and 95% intervals`}
      >
        <text x="0" y="27" className="fill-current text-[11px]">
          Base
        </text>
        <text x="0" y="69" className="fill-current text-[11px]">
          24h
        </text>
        {[
          { y: 24, summary: metric.baseline },
          { y: 66, summary: metric.scenario },
        ].map(({ y, summary }, index) => (
          <g key={index}>
            <line
              x1={x(summary.p025)}
              x2={x(summary.p975)}
              y1={y}
              y2={y}
              stroke={index === 0 ? "#64748b" : "#2563eb"}
              strokeWidth="8"
              strokeLinecap="round"
              opacity="0.35"
            />
            <circle
              cx={x(summary.median)}
              cy={y}
              r="5"
              fill={index === 0 ? "#334155" : "#1d4ed8"}
            />
          </g>
        ))}
      </svg>
      <p className="muted text-xs">
        Shaded ranges: 2.5th–97.5th percentiles; markers: medians. Conditional
        simulation intervals are not calibrated prediction intervals.
      </p>
    </figure>
  );
}

function SimulatorWorkspace({ slug }: { slug: string }): React.JSX.Element {
  const {
    data: repositories,
    loading: reposLoading,
    error: reposError,
    reload,
  } = useApi<Repository[]>(`/api/v1/tenants/${slug}/repos`);
  const [repositoryId, setRepositoryId] = useState("");
  const [seed, setSeed] = useState("20261223");
  const [replications, setReplications] = useState("100");
  const [calibrationMode, setCalibrationMode] = useState<
    "synthetic" | "historical"
  >("synthetic");
  const [result, setResult] = useState<ScenarioResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [backtest, setBacktest] = useState<BacktestResult | null>(null);
  const [backtestError, setBacktestError] = useState<string | null>(null);
  const [backtestLoading, setBacktestLoading] = useState(false);
  const requestSequence = useRef(0);
  const backtestSequence = useRef(0);

  function changeRepository(nextRepositoryId: string): void {
    requestSequence.current += 1;
    backtestSequence.current += 1;
    setRepositoryId(nextRepositoryId);
    setResult(null);
    setError(null);
    setBacktest(null);
    setBacktestError(null);
    setLoading(false);
    setBacktestLoading(false);
  }

  async function run(): Promise<void> {
    if (
      !repositoryId ||
      !Number.isInteger(Number(seed)) ||
      !Number.isInteger(Number(replications)) ||
      Number(seed) < 0 ||
      Number(replications) < 10 ||
      Number(replications) > 500
    ) {
      setError(
        "Choose a repository, a non-negative seed, and 10–500 replications.",
      );
      return;
    }
    const requestId = ++requestSequence.current;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const value = await apiPost<ScenarioResult>(
        `/api/v1/tenants/${slug}/simulator/scenario-runs`,
        {
          repository_id: repositoryId,
          calibration_mode: calibrationMode,
          seed: Number(seed),
          replications: Number(replications),
          weeks: 8,
        },
      );
      if (requestId === requestSequence.current) setResult(value);
    } catch (caught) {
      if (requestId === requestSequence.current)
        setError(
          caught instanceof Error
            ? caught.message
            : "Simulation request failed.",
        );
    } finally {
      if (requestId === requestSequence.current) setLoading(false);
    }
  }

  async function runBacktest(): Promise<void> {
    if (
      !Number.isInteger(Number(seed)) ||
      Number(seed) < 0 ||
      !Number.isInteger(Number(replications)) ||
      Number(replications) < 10 ||
      Number(replications) > 500
    ) {
      setBacktestError("Choose a non-negative seed and 10–500 replications.");
      return;
    }
    const requestId = ++backtestSequence.current;
    setBacktestLoading(true);
    setBacktestError(null);
    setBacktest(null);
    try {
      const value = await apiPost<BacktestResult>(
        `/api/v1/tenants/${slug}/simulator/backtests`,
        {
          fixture_id: "synthetic-known-outcomes-v1",
          seed: Number(seed),
          replications: Number(replications),
        },
      );
      if (requestId === backtestSequence.current) setBacktest(value);
    } catch (caught) {
      if (requestId === backtestSequence.current)
        setBacktestError(
          caught instanceof Error
            ? caught.message
            : "Synthetic backtest failed.",
        );
    } finally {
      if (requestId === backtestSequence.current) setBacktestLoading(false);
    }
  }

  return (
    <section className="mt-6 space-y-5" aria-label="Discrete-event simulator">
      <Panel>
        <h2 className="text-xl font-semibold">
          Conditional scenario simulator
        </h2>
        <p className="muted mt-2">
          A synthetic mechanics demonstration using the Method C discrete-event
          engine.
        </p>
        {reposLoading ? (
          <p role="status" className="mt-4">
            Loading repositories…
          </p>
        ) : null}
        {reposError ? (
          <div role="alert" className="mt-4">
            {reposError}
            <button className="ml-3 underline" onClick={reload}>
              Retry repositories
            </button>
          </div>
        ) : null}
        {!reposLoading && repositories?.length === 0 ? (
          <p className="mt-4" role="status">
            No repository is available for this workspace.
          </p>
        ) : null}
        <div className="mt-4 grid gap-4 sm:grid-cols-4">
          <label className="block text-sm font-medium">
            Repository
            <select
              aria-label="Repository"
              className="mt-1 block w-full rounded border p-2"
              value={repositoryId}
              onChange={(event) => changeRepository(event.target.value)}
            >
              <option value="">Select repository</option>
              {repositories?.map((repo) => (
                <option key={repo.id} value={repo.id}>
                  {repo.full_name}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-sm font-medium">
            Calibration mode
            <select
              aria-label="Calibration mode"
              className="mt-1 block w-full rounded border p-2"
              value={calibrationMode}
              onChange={(event) =>
                setCalibrationMode(
                  event.target.value as "synthetic" | "historical",
                )
              }
            >
              <option value="synthetic">Synthetic fixture</option>
              <option value="historical">
                Historical metadata (unavailable)
              </option>
            </select>
          </label>
          <label className="block text-sm font-medium">
            Simulation seed
            <input
              aria-label="Simulation seed"
              className="mt-1 block w-full rounded border p-2"
              inputMode="numeric"
              value={seed}
              onChange={(event) => setSeed(event.target.value)}
            />
          </label>
          <label className="block text-sm font-medium">
            Replications (10–500)
            <input
              aria-label="Replications"
              className="mt-1 block w-full rounded border p-2"
              inputMode="numeric"
              value={replications}
              onChange={(event) => setReplications(event.target.value)}
            />
          </label>
        </div>
        <p className="muted mt-3 text-sm">
          Scenario: cap first review latency at 24 elapsed hours. Historical
          calibration is currently unavailable.
        </p>
        <button
          type="button"
          onClick={() => void run()}
          disabled={loading || reposLoading || !repositories?.length}
          className="mt-4 rounded bg-[var(--primary)] px-4 py-2 font-semibold text-white disabled:opacity-50"
        >
          {loading
            ? "Running simulation…"
            : error
              ? "Retry simulation"
              : "Run scenario"}
        </button>
        <button
          type="button"
          onClick={() => void runBacktest()}
          disabled={backtestLoading}
          className="ml-2 mt-4 rounded border border-[var(--border)] px-4 py-2 font-semibold"
        >
          {backtestLoading ? "Running backtest…" : "Run synthetic backtest"}
        </button>
        {backtestError ? (
          <p role="alert" className="mt-3 text-sm">
            {backtestError}
          </p>
        ) : null}
        {error ? (
          <p role="alert" className="mt-3 text-sm">
            {error}
          </p>
        ) : null}
      </Panel>
      <Panel>
        <h2 className="text-lg font-semibold">
          Interpretation and limitations
        </h2>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-sm">
          <li>
            This is a hypothetical scenario, not a prediction of actual team
            performance.
          </li>
          <li>
            Reviewer capacity and resource contention are not modeled; no causal
            productivity improvement is established.
          </li>
          <li>
            Historical calibration may be unavailable until team decisions
            approve its chronology and eligibility.
          </li>
          <li>
            Conditional simulation intervals are not calibrated prediction
            intervals. Method C V3 empirical coverage was 82.9%; the predictive
            coverage criterion failed.
          </li>
        </ul>
      </Panel>
      {result?.status === "unavailable" ? (
        <Panel>
          <h2 className="font-semibold">Historical calibration unavailable</h2>
          <p role="status" className="mt-2">
            {result.message}
          </p>
        </Panel>
      ) : null}
      {result?.status === "available" && result.metrics ? (
        <Panel>
          <h2 className="text-xl font-semibold">Synthetic scenario results</h2>
          <p className="muted mt-1 text-sm">
            Conditional simulation percentiles · not validated predictive
            coverage
          </p>
          <div className="mt-4 grid gap-3 md:grid-cols-2">
            {(
              [
                ["weekly_pr_throughput_mean", "Weekly PR throughput"],
                ["work_in_progress_mean", "Work in progress"],
              ] as const
            ).map(([key, label]) => {
              const metric = result.metrics?.[key];
              return metric ? (
                <ComparisonChart key={key} label={label} metric={metric} />
              ) : null;
            })}
          </div>
          <div className="mt-4 space-y-4">
            {Object.entries(result.metrics).map(([key, metric]) => (
              <div key={key} className="rounded border p-3">
                <h3 className="font-semibold">{METRIC_LABELS[key] ?? key}</h3>
                <dl className="mt-2 grid grid-cols-1 gap-2 text-sm sm:grid-cols-3">
                  <div>
                    <dt className="muted">Baseline median [2.5th–97.5th]</dt>
                    <dd>
                      {metric.baseline.median?.toFixed(2) ?? "Unavailable"} [
                      {metric.baseline.p025?.toFixed(2) ?? "—"},{" "}
                      {metric.baseline.p975?.toFixed(2) ?? "—"}] · n=
                      {metric.baseline.n}
                    </dd>
                  </div>
                  <div>
                    <dt className="muted">24-hour scenario</dt>
                    <dd>
                      {metric.scenario.median?.toFixed(2) ?? "Unavailable"} [
                      {metric.scenario.p025?.toFixed(2) ?? "—"},{" "}
                      {metric.scenario.p975?.toFixed(2) ?? "—"}] · n=
                      {metric.scenario.n}
                    </dd>
                  </div>
                  <div>
                    <dt className="muted">Paired difference</dt>
                    <dd>
                      {metric.paired_delta.median?.toFixed(2) ?? "Unavailable"}{" "}
                      [{metric.paired_delta.p025?.toFixed(2) ?? "—"},{" "}
                      {metric.paired_delta.p975?.toFixed(2) ?? "—"}] · n=
                      {metric.paired_delta.n}
                    </dd>
                  </div>
                </dl>
              </div>
            ))}
          </div>
          {result.counts ? (
            <p className="muted mt-4 text-sm">
              Synthetic calibration PRs: {result.counts.synthetic_fit_prs};
              arrivals per replication: {result.counts.simulated_arrivals};
              replications: {result.counts.replications}.
            </p>
          ) : null}
          {result.counts ? (
            <p className="muted mt-1 text-sm">
              Censored simulation outcomes: baseline{" "}
              {result.counts.baseline_censored_total}; scenario{" "}
              {result.counts.scenario_censored_total}; excluded draft records:{" "}
              {result.counts.excluded_draft_total}.
            </p>
          ) : null}
        </Panel>
      ) : null}
      {backtest?.holdout?.metric_results ? (
        <Panel>
          <h2 className="text-lg font-semibold">
            Synthetic known-outcome backtest
          </h2>
          <p className="muted mt-1 text-sm">
            Four registered synthetic evaluation units; these results do not
            validate real-world prediction.
          </p>
          <dl className="mt-3 grid gap-3 sm:grid-cols-3">
            {Object.entries(backtest.holdout.metric_results).map(
              ([key, metric]) => (
                <div key={key} className="rounded border p-3">
                  <dt className="font-medium">{METRIC_LABELS[key] ?? key}</dt>
                  <dd className="muted mt-1 text-sm">
                    MAE {metric.errors?.mae?.toFixed(2) ?? "Unavailable"}; MAPE{" "}
                    {metric.errors?.mape_pct?.toFixed(1) ?? "Unavailable"}% (n=
                    {metric.evaluation_sample_n}, zero actual excluded=
                    {metric.errors?.zero_actual_n ?? 0}).
                  </dd>
                </div>
              ),
            )}
          </dl>
        </Panel>
      ) : null}
    </section>
  );
}

export function SimulatorPanel(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <SimulatorWorkspace key={slug} slug={slug} />}
    </RequireTenant>
  );
}
