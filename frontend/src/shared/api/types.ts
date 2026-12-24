export interface MetricKpi {
  key: string;
  value: number | null;
  as_of: string;
  n: number;
  unit: string;
  weak_signal?: boolean;
  meta?: Record<string, unknown>;
}

export interface Finding {
  id: string;
  rule_id: string;
  rule_version: number;
  severity: string;
  confidence: string;
  priority_score: number;
  status: string;
  title: string;
  description: string;
  scope: string | null;
  action: string | null;
  falsification: string | null;
  evidence: Record<string, unknown>;
  metrics: Record<string, unknown>;
  evidence_links: string[];
  dedupe_key: string;
  detected_at: string;
  resolved_at: string | null;
}

export interface FallbackMetric {
  metric: MetricKpi;
  reason: string;
}

export interface DashboardPayload {
  as_of: string;
  kpis: {
    prs_awaiting_review: MetricKpi;
    stale_issue_count: MetricKpi;
    milestone_completion: MetricKpi;
    review_concentration_hhi: MetricKpi;
  };
  has_milestones: boolean;
  milestone_fallback: FallbackMetric | null;
  top_findings: Finding[];
}

export interface ProgressWeek {
  week_start: string;
  week_end: string;
  issues_opened: number;
  issues_closed: number;
  prs_merged: number;
}

export interface ProgressPayload {
  as_of: string;
  weeks: number;
  series: ProgressWeek[];
  milestones: MetricKpi[];
  has_milestones: boolean;
  scope_change: MetricKpi;
  throughput_fallback: FallbackMetric | null;
}

export interface ContributionMember {
  login: string;
  prs_opened: number;
  reviews: number;
  issues_closed: number;
  commits: number;
}

export interface ContributionMapPayload {
  members: ContributionMember[];
  commits_reliable: boolean;
  commits_unreliable_reasons: string[];
}

export type CollaborationNodeKind = "member" | "module";

export interface CollaborationNode {
  id: string;
  kind: CollaborationNodeKind;
  label: string;
}

export type CollaborationEdgeKind =
  | "review"
  | "authored_in_module"
  | "co_change";

export interface CollaborationEdge {
  source: string;
  target: string;
  kind: CollaborationEdgeKind;
  count: number;
}

export interface CollaborationGraphPayload {
  nodes: CollaborationNode[];
  edges: CollaborationEdge[];
}

export interface ReadinessMemberCell {
  authored_prs: number;
  reviewed: number;
}

export interface ReadinessModuleRow {
  module: string;
  author_count: number;
  review_count: number;
  pr_count: number;
  members: Record<string, ReadinessMemberCell>;
}

export interface ReadinessMapPayload {
  enabled: boolean;
  modules: ReadinessModuleRow[];
}

export interface ConsentScopeState {
  scope: string;
  alias: string;
  version: number;
  granted: boolean;
  granted_at: string | null;
  withdrawn_at: string | null;
}

export interface ConsentsPayload {
  version: number;
  scopes: ConsentScopeState[];
}

export interface Citation {
  fact_id: string;
  text: string;
}

export interface WeeklySummaryPayload {
  status: "llm" | "template" | "refusal";
  text: string;
  provider: string;
  citations: Citation[];
}

export type AuditValid = boolean | "unknown";

export interface AuditVerifyPayload {
  valid: AuditValid;
  checked_entries: number;
  checkpoint_id: string | null;
  reason?: string;
}

export interface AuditEntry {
  id: string;
  actor_hash: string;
  action: string;
  resource: string;
  request_hash: string;
  prev_hash: string;
  entry_hash: string;
  created_at: string;
}

export interface MePayload {
  github_id: number;
  login: string;
  tenant_slug: string | null;
  role: string | null;
  member_id: string | null;
  authorized: boolean;
}

export type PulseQuestionKey = "satisfaction" | "learning" | "support";

export interface PulseSubmitPayload {
  satisfaction: number;
  learning: number;
  support: number;
}

export interface PulseSubmitResponse {
  id: string;
  week_start: string;
  submitted: boolean;
}

export interface PulseQuestionAggregate {
  mean: number | null;
  suppressed: boolean;
}

export interface PulseAggregatePayload {
  week_start: string;
  /** `0` when nobody answered, `null` when 1-2 answered (ADR-011), or `>= 3`. */
  respondents: number | null;
  suppressed: boolean;
  questions: Record<PulseQuestionKey, PulseQuestionAggregate>;
}

export interface SimulatorMetricDistribution {
  median: number | null;
  p025: number | null;
  p975: number | null;
  n: number;
}

export interface SimulatorMetricSummary {
  baseline: SimulatorMetricDistribution;
  scenario: SimulatorMetricDistribution;
  paired_delta: SimulatorMetricDistribution;
  interval_kind: "conditional_simulation";
  calibrated_prediction_interval: false;
}

export interface SimulatorScenarioAvailable {
  status: "available";
  simulator_version: string;
  scenario_definition: string;
  calibration: {
    mode: "synthetic";
    source: string;
    fit_n: number;
    future_data_excluded: boolean;
  };
  seed: number;
  replications: number;
  pairing: string;
  metrics: Record<string, SimulatorMetricSummary>;
  counts: Record<string, number>;
  limitations: string[];
  disclosures: {
    hypothetical_not_prediction: boolean;
    reviewer_capacity_not_modelled: boolean;
    causal_effect_not_established: boolean;
    conditional_interval_not_calibrated: boolean;
    method_c_v3_empirical_coverage: number;
    predictive_coverage_research_gate_passed: boolean;
  };
}

export interface SimulatorScenarioUnavailable {
  status: "unavailable";
  reason: string;
  message: string;
  synthetic_backtest_available: boolean;
  limitations: string[];
  disclosures: {
    hypothetical_not_prediction: boolean;
    method_c_v3_empirical_coverage: number;
    predictive_coverage_research_gate_passed: boolean;
  };
}

export type SimulatorScenarioResult =
  | SimulatorScenarioAvailable
  | SimulatorScenarioUnavailable;

export interface SimulatorBacktestResult {
  status: "available";
  fixture_id: string;
  holdout: {
    evaluation_unit: string;
    sample_n: number;
    metric_results: Record<
      string,
      {
        errors: {
          mae: number | null;
          mape_pct: number | null;
          zero_actual_n: number;
        } | null;
        actual: number[];
        predicted_median: number | null;
        evaluation_sample_n: number;
      }
    >;
    future_data_excluded: boolean;
    zero_actuals_excluded_from_mape: boolean;
  };
  conditional_interval: string;
  limitations: string[];
}
