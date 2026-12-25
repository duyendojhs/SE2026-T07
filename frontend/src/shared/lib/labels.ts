/**
 * Plain English for the identifiers the API uses. Requests, addresses and keys
 * keep the identifiers; only what a person reads goes through here. A value
 * that is not listed gets a neutral name, never the identifier itself.
 */

type Names = Record<string, string>;

function named(names: Names, key: string, fallback: string): string {
  return Object.hasOwn(names, key) ? names[key] : fallback;
}

// backend/app/rules/definitions
const RULES: Names = {
  module_coverage_risk: "Module with one author and no reviews",
  review_concentration: "Reviews concentrated on few people",
  review_latency: "Slow first reviews",
  review_too_fast: "Large pull request approved quickly",
  stale_issue: "Stale issues",
  stale_pr: "Stale pull requests",
  wip_limit: "Too many open pull requests",
};

export function ruleName(rule: string): string {
  return named(RULES, rule, "Other finding type");
}

export function severityName(severity: string): string {
  return named(
    {
      critical: "Critical",
      high: "High",
      warning: "Warning",
      medium: "Medium",
      low: "Low",
      info: "Info",
    },
    severity,
    "Unknown",
  );
}

export function findingStatusName(status: string): string {
  return named(
    { open: "Open", acknowledged: "Acknowledged", resolved: "Resolved" },
    status,
    "Unknown status",
  );
}

export function syncStatusName(status: string): string {
  return named(
    {
      pending: "Not synced yet",
      syncing: "Syncing",
      ready: "Synced",
      partial: "Partly synced",
      error: "Sync failed",
    },
    status,
    "Unknown",
  );
}

export function scopeName(scope: string): string {
  return named(
    { team: "Applies to the team", module: "Applies to one module" },
    scope,
    "Unknown scope",
  );
}

export function confidenceName(confidence: string): string {
  return named(
    {
      high: "High confidence",
      medium: "Medium confidence",
      low: "Low confidence",
    },
    confidence,
    "Unknown confidence",
  );
}

// Finding metrics, working agreement metrics and summary sources.
const METRICS: Names = {
  cycle_time_hours: "Median pull request cycle time (hours)",
  first_approval_minutes: "Minutes from opening to first approval",
  module_author_count: "Authors of the module",
  module_pr_count: "Pull requests in the module",
  module_review_count: "Reviews of the module",
  pr_changed_lines: "Changed lines",
  prs_awaiting_review: "Pull requests awaiting review",
  review_comment_count: "Review comments",
  review_concentration_hhi: "Review concentration (0 to 1)",
  review_latency_hours: "Median time to first review (hours)",
  stale_issue_count: "Stale issues",
  stale_pr_count: "Stale pull requests",
  target_cycle_hours: "Target pull request cycle time (hours)",
  throughput_per_week: "Pull requests merged per week",
  wip_count: "Open pull requests, without drafts",
};

export function metricName(metric: string): string {
  return named(METRICS, metric, "Other measure");
}

// The names of the metric list (backend/app/rules/agreement_catalog.py), for
// when that list cannot be loaded.
const AGREEMENT_METRICS: Names = {
  target_cycle_hours: "Target PR cycle time",
  review_latency_hours: "Median review latency",
  wip_count: "Open non-draft PR limit (WIP)",
  review_concentration_hhi: "Review concentration (HHI)",
};

/** A metric key with no listed name: one the team typed in itself. */
export function customMetricName(metric: string): string {
  if (Object.hasOwn(AGREEMENT_METRICS, metric)) {
    return AGREEMENT_METRICS[metric];
  }
  return Object.hasOwn(METRICS, metric)
    ? METRICS[metric]
    : `Custom metric “${metric.replace(/_/g, " ")}”`;
}

function counted(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

// What the sample size of a finding counts, per rule.
const SAMPLES: Record<string, [string, string]> = {
  module_coverage_risk: [
    "pull request in the module",
    "pull requests in the module",
  ],
  review_concentration: ["review by a person", "reviews by people"],
  review_latency: ["reviewed pull request", "reviewed pull requests"],
  review_too_fast: ["pull request", "pull requests"],
  stale_issue: ["issue on record", "issues on record"],
  stale_pr: ["pull request on record", "pull requests on record"],
  wip_limit: ["pull request on record", "pull requests on record"],
};

export function findingSample(rule: string, count: number): string {
  // Some findings carry no sample size and report 0.
  if (count === 0) return "Sample size: 0";
  const [one, many] = Object.hasOwn(SAMPLES, rule)
    ? SAMPLES[rule]
    : ["record", "records"];
  return `Based on ${counted(count, one, many)}`;
}

const KPI_SAMPLES: Record<string, [string, string]> = {
  prs_awaiting_review: ["pull request on record", "pull requests on record"],
  stale_issue_count: ["issue on record", "issues on record"],
  milestone_completion: ["issue in the milestone", "issues in the milestone"],
  review_concentration_hhi: ["review by a person", "reviews by people"],
};

export function kpiSample(metric: string, count: number): string {
  const [one, many] = Object.hasOwn(KPI_SAMPLES, metric)
    ? KPI_SAMPLES[metric]
    : ["record", "records"];
  return `Based on ${counted(count, one, many)}`;
}

/**
 * When a finding of this rule stops applying, as the shipped definition says it.
 * A working agreement can change three of the limits; the finding's evidence
 * then carries the one that was used.
 */
export function ruleClearsWhen(
  rule: string,
  evidence: Record<string, unknown>,
): string {
  const limit = (shipped: number): number =>
    typeof evidence.threshold_value === "number"
      ? evidence.threshold_value
      : shipped;
  const staleDays = (key: string): number => {
    const days = evidence[`${key}.meta.stale_after_days`];
    return typeof days === "number" ? days : 14;
  };
  switch (rule) {
    case "module_coverage_risk":
      return "The module no longer has exactly one author, or it has received a review.";
    case "review_concentration":
      return `Review concentration is below ${limit(0.5)}, or there are fewer than 6 reviews by people.`;
    case "review_latency":
      return `The median time to the first review is ${limit(48)} hours or less, or fewer than 6 pull requests have been reviewed by a person.`;
    case "review_too_fast":
      return "The pull request has fewer than 400 changed lines, its first approval came 5 minutes or more after it was opened, or it has at least one review comment.";
    case "stale_issue":
      return `No open issue has been without activity for ${staleDays("stale_issue_count")} days or more.`;
    case "stale_pr":
      return `No open pull request has been without activity for ${staleDays("stale_pr_count")} days or more.`;
    case "wip_limit":
      return `${limit(5)} or fewer pull requests are open, not counting drafts.`;
    default:
      return "Not available.";
  }
}

const CONSENTS: Names = {
  ingestion: "Repository activity",
  contribution_map: "Contribution map",
  ai_signal: "AI assistance labels",
  pulse: "Weekly pulse",
};

export function consentName(scope: string): string {
  return named(CONSENTS, scope, "Another consent");
}

const AUDIT_ACTIONS: Names = {
  "agreement.created": "Working agreement created",
  "consent.granted": "Consent granted",
  "consent.purge_reconciled": "Consent deletion reviewed",
  "consent.withdrawn": "Consent withdrawn",
  "demo.seeded": "Demo data loaded",
  "finding.acknowledged": "Finding acknowledged",
  "github.backfill": "GitHub history imported",
  "github.webhook": "GitHub event received",
  "installation.connected": "GitHub App connected",
  "installation.denied": "GitHub App installation refused",
  "intervention.created": "Intervention recorded",
  "issue.title.undo": "Issue title change undone",
  "member.personal_data_purged":
    "A member’s personal data deleted or anonymized",
  "pulse.submitted": "Pulse answers submitted",
  "retention.run": "Data retention run",
  "rules.evaluated": "Findings checked",
};

export function auditActionName(action: string): string {
  return named(AUDIT_ACTIONS, action, "Other action");
}

const GITHUB_EVENTS: Names = {
  installation: "GitHub App installation",
  installation_repositories: "Installed repositories",
  issue_comment: "Comment",
  issues: "Issue",
  ping: "Connection test",
  pull_request: "Pull request",
  pull_request_review: "Pull request review",
  pull_request_review_comment: "Review comment",
  push: "Push",
};

const IMPORTED: Names = {
  commits: "commits",
  issues: "issues",
  pull_requests: "pull requests",
};

/** What an audit entry is about. Internal record numbers are left out. */
export function auditResourceName(action: string, resource: string): string {
  if (action === "github.webhook") {
    return named(GITHUB_EVENTS, resource, "Other event");
  }
  if (action === "github.backfill") {
    const cut = resource.lastIndexOf("/");
    if (cut < 0) return "Repository data";
    const what = named(IMPORTED, resource.slice(cut + 1), "repository data");
    return `${resource.slice(0, cut)}: ${what}`;
  }
  if (resource === "retention") return "Data retention";
  if (/^repos\/.+\/title$/.test(resource)) return "Issue title";
  const colon = resource.indexOf(":");
  if (colon < 0) return "Other resource";
  const kind = resource.slice(0, colon);
  const value = resource.slice(colon + 1);
  switch (kind) {
    case "agreement":
      return `Agreement: ${customMetricName(value)}`;
    case "consent":
      // A reviewed deletion names the record, not the kind of consent.
      return Object.hasOwn(CONSENTS, value)
        ? `Consent: ${CONSENTS[value]}`
        : "Consent record";
    case "finding":
      return `Finding: ${ruleName(value.split("@")[0])}`;
    case "pulse":
      return `Pulse week of ${value}`;
    case "installation":
      return "GitHub App installation";
    case "intervention":
      return "Intervention";
    case "member":
      return "A member";
    case "tenant":
      return "This workspace";
    default:
      return "Other resource";
  }
}

/** Where a fact behind an answer comes from. */
export function sourceName(source: string): string {
  const [kind, value = ""] = source.split(":");
  if (kind === "metric") return metricName(value);
  if (source === "findings:active") return "Active findings";
  if (source === "findings:active:truncated") {
    return "Active findings, list cut short";
  }
  if (kind === "finding") return `Finding: ${ruleName(value)}`;
  return "Team data";
}

/** How a summary or an answer was written. */
export function answerKind(status: string, provider: string): string {
  // The built-in mock only repeats the facts, though it answers as "llm".
  if (status === "llm" && provider === "mock") return "Team metrics";
  return named(
    { llm: "AI-assisted", template: "Team metrics", refusal: "Not answered" },
    status,
    "Answer",
  );
}
