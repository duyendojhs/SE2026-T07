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
