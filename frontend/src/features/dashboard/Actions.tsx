import Link from "next/link";
import type { DashboardPayload, Finding } from "@/shared/api/types";
import { Card } from "@/shared/components/ui/Card";
import { findingSubject, formatTimestamp } from "@/shared/lib/format";
import { findingStatusName, ruleName, severityName } from "@/shared/lib/labels";

function FindingRow({ finding }: { finding: Finding }): React.JSX.Element {
  const action = finding.action?.trim();
  const subject = findingSubject(finding.evidence);
  return (
    <li className="shell-border flex flex-wrap items-start justify-between gap-3 border-t py-3 first:border-t-0">
      <div className="min-w-0 flex-1 basis-60">
        <Link
          className="group block w-fit max-w-full break-words focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--primary)]"
          href={`/findings/${finding.id}`}
        >
          {action ? (
            <span className="block font-semibold text-[var(--primary)] group-hover:underline">
              {action}
            </span>
          ) : null}
          <span
            className={`block ${action ? "text-sm" : "font-semibold text-[var(--primary)] group-hover:underline"}`}
          >
            {finding.title}
          </span>
          {subject ? (
            <span className="block text-sm [overflow-wrap:anywhere]">
              {subject}
            </span>
          ) : null}
        </Link>
        {!action ? (
          <p className="muted mt-1 text-sm">No recommended action available.</p>
        ) : null}
        <p className="muted mt-1 break-words text-xs [overflow-wrap:anywhere]">
          {severityName(finding.severity)} severity ·{" "}
          {findingStatusName(finding.status)} · {ruleName(finding.rule_id)}
        </p>
      </div>
      <Link
        href={`/coaching?finding=${encodeURIComponent(finding.id)}`}
        className="inline-flex min-h-10 items-center rounded-lg border border-[var(--control-border)] px-3 text-sm font-semibold hover:bg-[var(--surface-subtle)] sm:min-h-9"
      >
        Plan intervention<span className="sr-only"> for {finding.title}</span>
      </Link>
    </li>
  );
}

export function RecommendedActions({
  data,
}: {
  data: DashboardPayload;
}): React.JSX.Element {
  const total = data.analytics?.findings_by_rule?.reduce(
    (sum, rule) => sum + rule.count,
    0,
  );
  return (
    <Card id="recommended-actions">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Recommended actions</h2>
        <p className="flex flex-wrap items-center gap-x-3 text-sm">
          {/* The list behind the link also has resolved findings. */}
          {total === undefined ? null : (
            <span className="muted">{total} active</span>
          )}
          <Link
            href="/findings"
            className="inline-flex min-h-6 items-center text-[var(--primary)] underline"
          >
            View all findings →
          </Link>
        </p>
      </div>
      {data.top_findings.length === 0 ? (
        <p className="muted mt-3">No open findings right now.</p>
      ) : (
        <ul className="mt-2">
          {data.top_findings.slice(0, 3).map((finding) => (
            <FindingRow key={finding.id} finding={finding} />
          ))}
        </ul>
      )}
      <p className="muted mt-3 text-sm">
        As of {formatTimestamp(data.as_of)}. KPIs are team-level only.
      </p>
    </Card>
  );
}
