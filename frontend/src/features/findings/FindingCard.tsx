import Link from "next/link";
import type { Finding } from "@/shared/api/types";
import { Badge, type BadgeTone } from "@/shared/components/ui/Badge";
import { Button, ButtonLink } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { Notice } from "@/shared/components/ui/Notice";
import {
  findingSubject,
  formatNumber,
  formatTimestamp,
} from "@/shared/lib/format";
import {
  findingSample,
  findingStatusName,
  metricName,
  ruleName,
  severityName,
} from "@/shared/lib/labels";

const SEVERITY_TEXT: Record<string, string> = {
  critical: "text-[var(--danger-text)]",
  high: "text-[var(--danger-text)]",
  warning: "text-[var(--warning-text)]",
  medium: "text-[var(--warning-text)]",
};
const STATUS_TONE: Record<string, BadgeTone> = {
  open: "warning",
  acknowledged: "info",
  resolved: "success",
};

/** The stored values that have a readable name, then the sample size. */
function evidenceWords(finding: Finding): string {
  const parts: string[] = [];
  for (const [key, value] of Object.entries(finding.metrics ?? {})) {
    const name = metricName(key);
    if (typeof value === "number" && name !== "Other measure") {
      parts.push(`${name}: ${formatNumber(value)}`);
    }
  }
  const n = finding.metrics?.n;
  if (typeof n === "number" && n > 0) {
    parts.push(findingSample(finding.rule_id, n));
  }
  return parts.join(" · ");
}

export function FindingCard({
  finding,
  href,
  canAct,
  busy,
  error,
  linkRef,
  onAcknowledge,
}: {
  finding: Finding;
  href: string;
  /** Owners and members act; viewers only read. */
  canAct: boolean;
  busy: boolean;
  error: string | undefined;
  linkRef: (node: HTMLAnchorElement | null) => void;
  onAcknowledge: () => void;
}): React.JSX.Element {
  const subject = findingSubject(finding.evidence);
  const evidence = evidenceWords(finding);
  const errorId = `finding-error-${finding.id}`;
  // Tells the same buttons of different cards apart for screen readers.
  const about = (
    <span className="sr-only">
      : {[finding.title, subject].filter(Boolean).join(", ")}
    </span>
  );
  const detected = !Number.isNaN(Date.parse(finding.detected_at));

  return (
    <Card className="[overflow-wrap:anywhere] max-sm:!p-4">
      <div className="flex items-start justify-between gap-3">
        <p
          className={`text-xs font-semibold ${SEVERITY_TEXT[finding.severity] ?? "muted"}`}
        >
          {ruleName(finding.rule_id)} · {severityName(finding.severity)}{" "}
          severity
        </p>
        <Badge
          tone={STATUS_TONE[finding.status] ?? "neutral"}
          className="shrink-0 whitespace-nowrap"
        >
          {findingStatusName(finding.status)}
        </Badge>
      </div>
      <h3 className="mt-2 text-base font-semibold">
        <Link
          ref={linkRef}
          className="inline-block min-h-6 hover:underline"
          href={href}
        >
          {finding.title}
          {subject ? (
            <>
              {" "}
              <span className="block font-medium">{subject}</span>
            </>
          ) : null}
        </Link>
      </h3>
      {finding.action ? (
        <p className="mt-2 text-sm">
          <span className="font-semibold">Suggested action:</span>{" "}
          {finding.action}
        </p>
      ) : null}
      {evidence ? (
        <p className="muted mt-1 text-sm tabular-nums">{evidence}</p>
      ) : null}
      {detected ? (
        <p className="muted mt-1 text-xs">
          Detected{" "}
          <time dateTime={finding.detected_at}>
            {formatTimestamp(finding.detected_at)}
          </time>
        </p>
      ) : null}
      {canAct && finding.status !== "resolved" ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {finding.status === "open" ? (
            <Button
              type="button"
              aria-disabled={busy}
              aria-busy={busy}
              aria-describedby={error ? errorId : undefined}
              onClick={onAcknowledge}
              className="max-sm:!px-2"
            >
              {busy ? "Acknowledging…" : "Acknowledge finding"}
              {about}
            </Button>
          ) : null}
          <ButtonLink
            href={`/coaching?finding=${encodeURIComponent(finding.id)}`}
            className="max-sm:!px-2"
          >
            Plan intervention
            {about}
          </ButtonLink>
        </div>
      ) : null}
      {error ? (
        <Notice tone="danger" className="mt-3">
          <p id={errorId} role="alert">
            {error}
          </p>
        </Notice>
      ) : null}
    </Card>
  );
}
