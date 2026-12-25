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
  /** Absent in answers from before #318. */
  analytics?: DashboardAnalytics;
}

export interface AnalyticsWeek {
  week_start: string;
  week_end: string;
  prs_merged: number;
  issues_opened: number;
  issues_closed: number;
  first_review_median_hours: number | null;
  first_review_n: number;
}

export interface OpenAgeGroups {
  under_7: number;
  from_7_to_14: number;
  over_14: number;
}

export interface DashboardAnalytics {
  weeks: number;
  window_start: string;
  window_end: string;
  weekly: AnalyticsWeek[];
  totals: { prs_merged: number; issues_opened: number; issues_closed: number };
  first_review_target_hours?: number | null;
  cycle_time?: {
    n: number;
    weak_signal: boolean;
    p50_hours: number | null;
    p75_hours: number | null;
    p90_hours: number | null;
    open_n: number;
    paired_n: number;
    first_review_wait_p50_hours: number | null;
    review_to_merge_p50_hours: number | null;
  };
  pr_sizes?: {
    n: number;
    unknown_n: number;
    threshold_lines: number;
    buckets: Array<{ key: string; count: number }>;
  };
  open_age?: {
    stale_after_days: number;
    prs: OpenAgeGroups;
    issues: OpenAgeGroups;
  };
  findings_by_rule?: Array<{
    rule_id: string;
    severity: string;
    count: number;
  }>;
  members?: { active_n: number; activity_consent_n: number };
}

export interface ProgressWeek {
  week_start: string;
  week_end: string;
  issues_opened: number;
  issues_closed: number;
  prs_merged: number;
  /** Median hours to the first review by a person; null without one. */
  first_review_median_hours?: number | null;
  first_review_n?: number;
}

export interface MilestoneBurnup {
  milestone: string;
  due_on: string | null;
  /** Share of the time to the due date that has passed; null without one. */
  time_elapsed_percent: number | null;
  /** Closed issues without a usable close time: only the last point has them. */
  undated_closed_n: number;
  points: Array<{ week_end: string; scope: number; completed: number }>;
}

export interface MilestoneForecast {
  milestone: string | null;
  status: "ok" | "weak_signal" | "complete" | "not_applicable";
  remaining: number;
  weeks_of_data: number;
  p50_weeks: number | null;
  p80_weeks: number | null;
  prob_finish_by_deadline: number | null;
  median_weekly_closes: number | null;
}

export interface ProgressPayload {
  as_of: string;
  weeks: number;
  series: ProgressWeek[];
  milestones: MetricKpi[];
  milestone_forecasts?: MilestoneForecast[];
  burnup?: MilestoneBurnup[];
  has_milestones: boolean;
  scope_change: MetricKpi;
  throughput_fallback: FallbackMetric | null;
}

export interface SyncRepoResult {
  status: string;
  counts: Record<string, number>;
  errors: string[];
  backfill_days: number;
  issue_title_undo_handles?: Array<{
    issue_id: string;
    issue_number: number;
    sync_id: string;
  }>;
}

export interface AgreementMetricOption {
  metric_key: string;
  label: string;
  unit: string;
  default_comparator: string;
  default_target: number;
  enforced_by: string;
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
  "review" | "authored_in_module" | "co_change";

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
  demo_mode?: boolean;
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

export interface AgreementItem {
  id: string;
  tenant_id: string;
  name: string;
  metric_key: string;
  comparator: string;
  target: number;
  active_from: string;
  active_to: string | null;
  created_by: string | null;
  enforced_by: string | null;
}

export interface InterventionItem {
  id: string;
  tenant_id: string;
  finding_id: string | null;
  action: string;
  owner_member_id: string | null;
  planned_at: string | null;
  expected_effect: string | null;
  measured_at: string | null;
  actual_effect: string | null;
  notes: string | null;
}

export interface EffectWindowSummary {
  n: number;
  median_cycle_hours: number | null;
}

export interface InterventionEffectPayload {
  intervention_id: string;
  planned_at: string | null;
  window_days: number;
  min_n: number;
  status: "measured" | "insufficient_data" | "not_scheduled";
  baseline?: EffectWindowSummary;
  post?: EffectWindowSummary;
  delta_median_hours?: number | null;
}

export interface QACitation {
  fact_id: string;
  text: string;
  source: string;
}

export interface QAResponse {
  status: "llm" | "template" | "refusal";
  text: string;
  provider: string;
  tool: string | null;
  as_of: string;
  citations: QACitation[];
}

export interface PerceptionGapPayload {
  window_start: string;
  window_end: string;
  min_n: number;
  merged_prs: number;
  reviews_counted: number;
  target_source: string;
  status: "measured" | "insufficient_data";
  flow_score: number | null;
  collab_score: number | null;
  composite: number | null;
  median_cycle_hours?: number;
  target_cycle_hours?: number;
  hhi?: number;
}
