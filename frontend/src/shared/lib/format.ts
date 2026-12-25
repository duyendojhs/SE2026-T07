import type { MetricKpi } from "@/shared/api/types";

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (Number.isInteger(value)) return String(value);
  return String(Number(value.toFixed(2)));
}

export function formatKpiValue(metric: MetricKpi): string {
  if (metric.value === null || metric.value === undefined) return "—";
  if (metric.unit === "percent") return `${metric.value.toFixed(1)}%`;
  return formatNumber(metric.value);
}

/** A UTC time such as "Dec 20, 2026, 8:30 AM UTC"; other text stays as sent. */
export function formatTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  }).format(date);
}

/** A day such as "Dec 3", in UTC like every time on the page. */
export function formatDay(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

export function metaString(metric: MetricKpi, key: string): string | null {
  const value = metric.meta?.[key];
  return typeof value === "string" ? value : null;
}

export function metaNumber(metric: MetricKpi, key: string): number | null {
  const value = metric.meta?.[key];
  return typeof value === "number" ? value : null;
}

export function metaBoolean(metric: MetricKpi, key: string): boolean | null {
  const value = metric.meta?.[key];
  return typeof value === "boolean" ? value : null;
}

export function isWeakSignal(metric: MetricKpi): boolean {
  if (typeof metric.weak_signal === "boolean") return metric.weak_signal;
  return metric.n < 6;
}

/** What a finding is about. Only the module and PR number are ever shown. */
export function findingSubject(
  evidence: Record<string, unknown> | undefined,
): string {
  const parts: string[] = [];
  const moduleName = evidence?.module;
  if (typeof moduleName === "string" && moduleName) {
    parts.push(`Module: ${moduleName}`);
  }
  const prNumber = evidence?.pr_number;
  if (Number.isInteger(prNumber)) parts.push(`PR #${prNumber}`);
  return parts.join(" · ");
}
