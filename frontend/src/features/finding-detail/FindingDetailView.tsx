"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { CardShape, Loading } from "@/shared/components/ui/Loading";
import { acknowledgeError, acknowledgeFinding } from "@/shared/api/findings";
import { ApiError } from "@/shared/api/http";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { Notice } from "@/shared/components/ui/Notice";
import {
  findingSubject,
  formatNumber,
  isWeakSignal,
  metaNumber,
} from "@/shared/lib/format";
import {
  confidenceName,
  findingSample,
  findingStatusName,
  metricName,
  ruleClearsWhen,
  ruleName,
  scopeName,
  severityName,
} from "@/shared/lib/labels";
import { Button, ButtonLink } from "@/shared/components/ui/Button";
import { Badge, type BadgeTone } from "@/shared/components/ui/Badge";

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

// One sentence for each rule in backend/app/rules/definitions: first what the
// records show, then an effect that is only possible.
const WHY_IT_MATTERS: Record<string, string> = {
  module_coverage_risk:
    "The pull requests that touch this module have one recorded author and no recorded review, so knowledge of it may rest with one person.",
  review_concentration:
    "Most recorded reviews come from few people, so the team may rely on them more than it wants to.",
  review_latency:
    "At least half of the reviewed pull requests waited longer than the limit for their first review, which can hold up the work that follows.",
  review_too_fast:
    "A large change approved within minutes and without comments may not have been read closely.",
  stale_issue:
    "Open issues with no recorded recent activity can leave it unclear whether the team still plans to do them.",
  stale_pr:
    "Open pull requests with no recorded recent activity can fall behind the main branch.",
  wip_limit:
    "More pull requests are open than the limit, not counting drafts, which can split the team's attention.",
};

function resolvedSentence(resolvedAt: string | null): string {
  if (!resolvedAt) return "This finding is resolved.";
  const resolved = new Date(resolvedAt);
  if (Number.isNaN(resolved.getTime())) return "This finding is resolved.";
  const date = new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(resolved);
  return `This finding was resolved on ${date}.`;
}

/** The API builds these links; only web addresses become something to click. */
function isWebAddress(link: string): boolean {
  try {
    return ["http:", "https:"].includes(new URL(link).protocol);
  } catch {
    return false;
  }
}

function MetricList({ finding }: { finding: Finding }): React.JSX.Element {
  // The sample size and the weak-signal flag are shown under "How sure this is".
  const entries = Object.entries(finding.metrics).filter(
    ([key]) => key !== "n" && key !== "weak_signal",
  );
  if (entries.length === 0) return <p className="muted">No values stored.</p>;
  return (
    <dl className="grid grid-cols-1 gap-y-2 tabular-nums sm:gap-y-1">
      {entries.map(([key, value]) => (
        <div
          key={key}
          className="grid min-w-0 grid-cols-1 gap-x-8 sm:grid-cols-[minmax(12rem,max-content)_minmax(0,1fr)]"
        >
          <dt className="muted min-w-0 break-words [overflow-wrap:anywhere]">
            {metricName(key)}
          </dt>
          <dd className="min-w-0 break-words [overflow-wrap:anywhere]">
            {typeof value === "number" ? formatNumber(value) : "—"}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Confidence({ finding }: { finding: Finding }): React.JSX.Element {
  const n = metaNumber(
    { key: "n", value: null, as_of: "", n: 0, unit: "", meta: finding.metrics },
    "n",
  );
  const weak =
    typeof finding.metrics.weak_signal === "boolean"
      ? finding.metrics.weak_signal
      : isWeakSignal({
          key: "n",
          value: null,
          as_of: "",
          n: n ?? 0,
          unit: "",
        });
  return (
    <>
      <p>{confidenceName(finding.confidence)}</p>
      {n !== null ? (
        <p className="muted mt-1">
          {findingSample(finding.rule_id, n)}
          {weak ? (
            <>
              {" "}
              <Badge tone="warning">Weak signal</Badge>
            </>
          ) : null}
        </p>
      ) : null}
    </>
  );
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <section className="mt-5 min-w-0 text-sm break-words [overflow-wrap:anywhere]">
      <h3 className="text-sm font-semibold">{title}</h3>
      <div className="mt-2">{children}</div>
    </section>
  );
}

function FindingDetailContent({
  slug,
  findingId,
  role,
}: {
  slug: string;
  findingId: string;
  role: string | null;
}): React.JSX.Element {
  const { data, error, errorStatus, loading, reload } = useApi<Finding>(
    `/api/v1/tenants/${slug}/findings/${findingId}`,
  );
  const [actionError, setActionError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [ackOverride, setAckOverride] = useState<Finding | null>(null);
  const [busy, setBusy] = useState(false);
  // Hand the list its filters back; the list drops values it does not know.
  const search = useSearchParams();
  const filters = new URLSearchParams();
  for (const key of ["rule", "severity", "status"]) {
    const value = search?.get(key);
    if (value) filters.set(key, value);
  }
  const listQuery = filters.toString();
  const inFlightRef = useRef(false);
  const activeRef = useRef(true);
  const pendingFocusRef = useRef<"acknowledged" | "resolved" | "retry" | null>(
    null,
  );
  const headingRef = useRef<HTMLHeadingElement>(null);
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const notFoundRef = useRef<HTMLParagraphElement>(null);
  const actionErrorId = useId();
  const canAcknowledge = role === "owner" || role === "member";
  const activeData = data ?? ackOverride;

  useEffect(() => {
    activeRef.current = true;
    return () => {
      activeRef.current = false;
    };
  }, []);

  useEffect(() => {
    const pending = pendingFocusRef.current;
    if (!pending) return;
    if (pending === "acknowledged" && activeData?.status === "acknowledged") {
      pendingFocusRef.current = null;
      headingRef.current?.focus();
      return;
    }
    if (pending === "resolved" && activeData?.status === "resolved") {
      pendingFocusRef.current = null;
      // The button is gone; move focus only if nothing else has taken it.
      if (document.activeElement === document.body) headingRef.current?.focus();
      return;
    }
    if (pending === "retry" && !loading) {
      pendingFocusRef.current = null;
      if (error) {
        (retryButtonRef.current ?? notFoundRef.current)?.focus();
      } else if (activeData) {
        headingRef.current?.focus();
      } else {
        notFoundRef.current?.focus();
      }
    }
  }, [activeData, error, loading]);

  function handleRetry(): void {
    pendingFocusRef.current = "retry";
    reload();
  }

  async function acknowledge(): Promise<void> {
    if (
      inFlightRef.current ||
      busy ||
      !canAcknowledge ||
      activeData?.status !== "open"
    ) {
      return;
    }
    inFlightRef.current = true;
    setBusy(true);
    setActionError(null);
    setStatusMessage("Acknowledging finding…");
    try {
      const updated = await acknowledgeFinding(slug, findingId);
      if (!activeRef.current) return;
      if (updated) {
        setAckOverride(updated);
        setStatusMessage("Finding acknowledged.");
        pendingFocusRef.current = "acknowledged";
        reload();
      } else {
        setStatusMessage("");
        setActionError("Could not confirm finding acknowledgement.");
      }
    } catch (reason) {
      if (!activeRef.current) return;
      setStatusMessage("");
      setActionError(acknowledgeError(reason));
      if (reason instanceof ApiError && reason.status === 409) {
        // Keep the finding on screen while it reloads.
        setAckOverride(activeData);
        pendingFocusRef.current = "resolved";
        reload();
      }
    } finally {
      inFlightRef.current = false;
      if (activeRef.current) setBusy(false);
    }
  }

  const backLink = (
    <Link
      href={listQuery ? `/findings?${listQuery}` : "/findings"}
      className="mt-5 inline-flex min-h-10 items-center text-sm text-[var(--primary)] underline sm:min-h-6"
    >
      Back to findings
    </Link>
  );

  if (loading && !activeData)
    return (
      <Loading label="Loading finding…" className="space-y-5">
        <CardShape body="h-56" />
        <CardShape body="h-72" />
      </Loading>
    );
  if (error && !activeData) {
    // 422 is a malformed id: retrying cannot help either.
    const missing = errorStatus === 404 || errorStatus === 422;
    return (
      <Panel>
        <Notice tone="danger">
          <p
            ref={notFoundRef}
            tabIndex={-1}
            role="alert"
            className="break-words [overflow-wrap:anywhere]"
          >
            {missing
              ? "This finding does not exist or is no longer available."
              : error}
          </p>
        </Notice>
        {missing ? null : (
          <Button
            ref={retryButtonRef}
            type="button"
            onClick={handleRetry}
            className="mr-4 mt-4"
          >
            Retry
          </Button>
        )}
        {backLink}
      </Panel>
    );
  }
  if (!activeData) {
    return (
      <Panel>
        <p ref={notFoundRef} tabIndex={-1}>
          Finding not found.
        </p>
      </Panel>
    );
  }

  const subject = findingSubject(activeData.evidence);
  const why = Object.hasOwn(WHY_IT_MATTERS, activeData.rule_id)
    ? WHY_IT_MATTERS[activeData.rule_id]
    : null;

  return (
    <div className="space-y-5">
      <Link
        href={listQuery ? `/findings?${listQuery}` : "/findings"}
        className="inline-flex min-h-10 items-center text-sm text-[var(--primary)] underline sm:min-h-6"
      >
        ← Findings
      </Link>
      <Panel>
        <div className="flex items-start justify-between gap-3">
          <p
            className={`min-w-0 text-xs font-semibold [overflow-wrap:anywhere] ${SEVERITY_TEXT[activeData.severity] ?? "muted"}`}
          >
            {ruleName(activeData.rule_id)} · {severityName(activeData.severity)}{" "}
            severity
            {activeData.scope ? ` · ${scopeName(activeData.scope)}` : ""}
          </p>
          <Badge
            tone={STATUS_TONE[activeData.status] ?? "neutral"}
            className="shrink-0 whitespace-nowrap"
          >
            {findingStatusName(activeData.status)}
          </Badge>
        </div>
        <h2
          ref={headingRef}
          tabIndex={-1}
          className="mt-2 break-words text-base font-semibold [overflow-wrap:anywhere]"
        >
          {activeData.title}
        </h2>
        {subject ? (
          <p className="font-medium break-words [overflow-wrap:anywhere]">
            {subject}
          </p>
        ) : null}
        {activeData.description !== activeData.action ? (
          <p className="mt-2 text-sm leading-relaxed break-words [overflow-wrap:anywhere]">
            {activeData.description}
          </p>
        ) : null}
        {activeData.status === "resolved" ? (
          <p className="mt-2 text-sm">
            {resolvedSentence(activeData.resolved_at)}
          </p>
        ) : null}
        {why ? <Section title="Why it matters">{why}</Section> : null}
        <Section title="What to do">
          {activeData.action ?? "Not available."}
          {canAcknowledge && activeData.status !== "resolved" ? (
            <div className="mt-3 flex flex-wrap gap-2">
              {activeData.status === "open" ? (
                <Button
                  type="button"
                  aria-disabled={busy}
                  aria-busy={busy}
                  aria-describedby={actionError ? actionErrorId : undefined}
                  onClick={() => void acknowledge()}
                  className={busy ? "max-sm:!px-2 cursor-wait" : "max-sm:!px-2"}
                >
                  {busy ? "Acknowledging…" : "Acknowledge finding"}
                </Button>
              ) : null}
              <ButtonLink
                href={`/coaching?finding=${encodeURIComponent(activeData.id)}`}
                className="max-sm:!px-2"
              >
                Plan intervention
              </ButtonLink>
            </div>
          ) : null}
        </Section>
        <p
          role="status"
          aria-live="polite"
          className={statusMessage ? "mt-3 text-sm" : "sr-only"}
        >
          {statusMessage}
        </p>
        {actionError ? (
          <Notice tone="danger" className="mt-3">
            <p
              id={actionErrorId}
              role="alert"
              className="break-words [overflow-wrap:anywhere]"
            >
              {actionError}
            </p>
          </Notice>
        ) : null}
        {error ? (
          <Notice tone="danger" className="mt-3">
            <p role="alert" className="break-words [overflow-wrap:anywhere]">
              {error}
            </p>
          </Notice>
        ) : null}
      </Panel>
      <Panel>
        <h2 className="text-base font-semibold">Evidence and limits</h2>
        <Section title="Measured values">
          <MetricList finding={activeData} />
        </Section>
        <Section title="Evidence links">
          {activeData.evidence_links.length === 0 ? (
            <p className="muted">No direct links.</p>
          ) : (
            <ul className="space-y-1">
              {activeData.evidence_links.map((link) => (
                <li key={link} className="min-w-0 break-all">
                  {isWebAddress(link) ? (
                    <a
                      className="inline-block min-h-10 break-all py-2.5 text-[var(--primary)] underline [overflow-wrap:anywhere] sm:min-h-6 sm:py-1"
                      href={link}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {link}
                      <span className="sr-only"> (opens in a new tab)</span>
                    </a>
                  ) : (
                    link
                  )}
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section title="When this no longer applies">
          {/* The API sends one only for a definition it still ships. */}
          {activeData.falsification
            ? ruleClearsWhen(activeData.rule_id, activeData.evidence)
            : "Not available."}
        </Section>
        <Section title="How sure this is">
          <Confidence finding={activeData} />
        </Section>
        {backLink}
      </Panel>
    </div>
  );
}

export function FindingDetailView({
  findingId,
}: {
  findingId: string;
}): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => (
        <FindingDetailContent
          key={`${slug}:${findingId}`}
          slug={slug}
          findingId={findingId}
          role={me.role}
        />
      )}
    </RequireTenant>
  );
}
