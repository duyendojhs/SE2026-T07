"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type MouseEvent,
  type ReactNode,
} from "react";
import { FileText, Info, X } from "lucide-react";
import { useApi } from "@/shared/api/useApi";
import type { WeeklySummaryPayload } from "@/shared/api/types";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { EmptyState } from "@/shared/components/ui/EmptyState";
import { Notice } from "@/shared/components/ui/Notice";
import { answerKind } from "@/shared/lib/labels";
import { FactsQaPanel } from "./FactsQaPanel";
import {
  answerBadgeTone,
  buildCitationIndex,
  CITATION_TOKEN_RE,
  classifyClaimSection,
  formatCitationRangeHint,
  isSupportedClaim,
  parseNarrative,
  UNAVAILABLE_COPY,
} from "./summaryClaims";

const PAGE_DESCRIPTION =
  "Explore this week’s results and the evidence behind them.";

const RATE_LIMIT_SUMMARY_COPY =
  "Too many requests right now. Please wait a moment and try again.";

function SummaryHeader({
  actions,
}: {
  actions?: ReactNode;
}): React.JSX.Element {
  return (
    <PageHeader
      title="Weekly summary"
      description={PAGE_DESCRIPTION}
      actions={actions}
    />
  );
}

function ClaimText({
  claim,
  targetIdByFactId,
  claimIndex,
  activeFactId,
  onCitationClick,
}: {
  claim: string;
  targetIdByFactId: Map<string, string>;
  claimIndex: number;
  activeFactId: string | null;
  onCitationClick: (
    event: MouseEvent<HTMLAnchorElement>,
    factId: string,
    targetId: string,
  ) => void;
}): React.JSX.Element {
  const nodes: ReactNode[] = [];
  const regex = new RegExp(CITATION_TOKEN_RE.source, "g");
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(claim)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(claim.slice(lastIndex, match.index));
    }
    const token = match[0];
    const factId = token.slice(1, -1);
    const targetId = targetIdByFactId.get(factId);
    if (targetId) {
      const isActive = activeFactId === factId;
      nodes.push(
        <a
          key={`${claimIndex}-${match.index}-${factId}`}
          href={`#${targetId}`}
          aria-label={`Citation [${factId}]`}
          aria-current={isActive ? "location" : undefined}
          onClick={(event) => onCitationClick(event, factId, targetId)}
          className={`inline-flex min-h-6 items-center rounded px-1 font-semibold tabular-nums underline underline-offset-2 transition-colors duration-150 ${
            isActive
              ? "bg-[var(--primary)] text-white no-underline"
              : "text-[var(--primary)] hover:bg-[var(--primary-soft)]"
          }`}
        >
          {token}
        </a>,
      );
    } else {
      nodes.push(token);
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < claim.length) {
    nodes.push(claim.slice(lastIndex));
  }

  return <>{nodes}</>;
}

function WeeklySummaryContent({ slug }: { slug: string }): React.JSX.Element {
  const { data, error, errorStatus, loading, reload } =
    useApi<WeeklySummaryPayload>(`/api/v1/tenants/${slug}/weekly-summary`);
  const retryButtonRef = useRef<HTMLButtonElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const noDataRef = useRef<HTMLDivElement>(null);
  const pendingRetryFocusRef = useRef(false);
  const lastTriggerRef = useRef<HTMLAnchorElement | null>(null);
  const citationRefs = useRef<Map<string, HTMLLIElement>>(new Map());
  const [activeFactId, setActiveFactId] = useState<string | null>(null);

  const clearCitation = useCallback((restoreFocus: boolean): void => {
    setActiveFactId(null);
    if (
      typeof window !== "undefined" &&
      window.location.hash.startsWith("#summary-fact-")
    ) {
      window.history.replaceState(
        null,
        "",
        window.location.pathname + window.location.search,
      );
    }
    if (restoreFocus && lastTriggerRef.current?.isConnected) {
      lastTriggerRef.current.focus();
    }
  }, []);

  useEffect(() => {
    pendingRetryFocusRef.current = false;
    lastTriggerRef.current = null;
  }, [slug]);

  useEffect(() => {
    if (!activeFactId) return;
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      clearCitation(true);
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [activeFactId, clearCitation]);

  useEffect(() => {
    if (!pendingRetryFocusRef.current || loading) return;
    pendingRetryFocusRef.current = false;
    if (error) {
      retryButtonRef.current?.focus();
    } else if (data) {
      contentRef.current?.focus();
    } else {
      noDataRef.current?.focus();
    }
  }, [data, error, loading]);

  function handleRetry(): void {
    pendingRetryFocusRef.current = true;
    reload();
  }

  const handleCitationClick = useCallback(
    (
      event: MouseEvent<HTMLAnchorElement>,
      factId: string,
      targetId: string,
    ): void => {
      event.preventDefault();
      if (activeFactId === factId) {
        lastTriggerRef.current = event.currentTarget;
        clearCitation(false);
        return;
      }
      lastTriggerRef.current = event.currentTarget;
      setActiveFactId(factId);
      const target =
        citationRefs.current.get(factId) ?? document.getElementById(targetId);
      target?.scrollIntoView?.({ block: "nearest" });
      target?.focus?.({ preventScroll: true });
    },
    [activeFactId, clearCitation],
  );

  if (loading) {
    return (
      <>
        <SummaryHeader />
        <Card>
          <p role="status" className="muted text-sm">
            Loading weekly summary…
          </p>
          <div aria-hidden="true" className="mt-4 space-y-3">
            <div className="h-4 w-1/3 rounded bg-[var(--surface-subtle)]" />
            <div className="h-16 rounded-lg bg-[var(--surface-subtle)]" />
            <div className="h-16 rounded-lg bg-[var(--surface-subtle)]" />
          </div>
        </Card>
      </>
    );
  }

  if (error) {
    const message = errorStatus === 429 ? RATE_LIMIT_SUMMARY_COPY : error;
    return (
      <>
        <SummaryHeader />
        <Card>
          <Notice tone="danger" role="alert">
            <p className="break-words [overflow-wrap:anywhere]">{message}</p>
          </Notice>
          <Button
            ref={retryButtonRef}
            type="button"
            onClick={handleRetry}
            className="mt-4"
          >
            Retry
          </Button>
        </Card>
      </>
    );
  }

  if (!data) {
    return (
      <>
        <SummaryHeader />
        <div ref={noDataRef} tabIndex={-1} className="rounded-xl">
          <EmptyState title="No summary yet">
            No summary available. Once repository activity is synced, your
            weekly brief will appear here.
          </EmptyState>
        </div>
      </>
    );
  }

  const {
    items: citationItems,
    targetIdByFactId,
    citationByFactId,
  } = buildCitationIndex(data.citations);
  const { claims } = parseNarrative(data.text);
  const supportedClaims = claims.filter((claim) =>
    isSupportedClaim(claim, targetIdByFactId),
  );
  const deliveryClaims = supportedClaims.filter(
    (claim) => classifyClaimSection(claim, citationByFactId) === "delivery",
  );
  const riskClaims = supportedClaims.filter(
    (claim) => classifyClaimSection(claim, citationByFactId) === "risks",
  );

  const sourceLabel = answerKind(data.status, data.provider);
  const sourceTone = answerBadgeTone(data.status, data.provider);
  const citationHint = formatCitationRangeHint(citationItems);
  const isRefusal = data.status === "refusal";

  return (
    <div ref={contentRef} tabIndex={-1} className="rounded-xl">
      <SummaryHeader
        actions={
          <Badge
            tone={sourceTone}
            data-testid="summary-status"
            className="rounded-full border border-[var(--border)] px-3 py-1"
          >
            {sourceLabel}
          </Badge>
        }
      />
      <div className="grid min-w-0 grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <Card className="min-w-0">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-base font-semibold">Executive brief</h2>
            {citationHint ? (
              <p className="muted text-xs tabular-nums">{citationHint}</p>
            ) : null}
          </div>

          {isRefusal ? (
            <Notice tone="warning" className="mt-4 flex items-start gap-2.5">
              <Info
                aria-hidden="true"
                size={18}
                className="mt-0.5 shrink-0 text-[var(--warning-text)]"
              />
              <div className="min-w-0">
                <p
                  className="break-words leading-relaxed [overflow-wrap:anywhere]"
                  data-testid="summary-text"
                >
                  {data.text}
                </p>
                <p className="mt-1 text-xs">
                  Sync more repository activity to generate a weekly brief with
                  citations.
                </p>
              </div>
            </Notice>
          ) : supportedClaims.length === 0 ? (
            <div className="mt-4" data-testid="summary-text">
              <EmptyState title="No supported claims">
                {UNAVAILABLE_COPY}
              </EmptyState>
            </div>
          ) : (
            <div className="mt-4 space-y-4" data-testid="summary-text">
              {deliveryClaims.length > 0 ? (
                <section
                  aria-label="Delivery and review speed"
                  className="rounded-lg border border-[var(--border)] bg-[var(--background)] p-4"
                >
                  <h3 className="text-sm font-semibold">
                    Delivery &amp; review speed
                  </h3>
                  <ul className="mt-2 list-disc space-y-2 pl-5 text-sm leading-relaxed">
                    {deliveryClaims.map((claim, index) => (
                      <li
                        key={`delivery-${index}-${claim}`}
                        className="break-words [overflow-wrap:anywhere]"
                      >
                        <ClaimText
                          claim={claim}
                          targetIdByFactId={targetIdByFactId}
                          claimIndex={index}
                          activeFactId={activeFactId}
                          onCitationClick={handleCitationClick}
                        />
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}

              {riskClaims.length > 0 ? (
                <section
                  aria-label="Risks and findings to address"
                  className="rounded-lg border border-[var(--warning)] bg-[var(--surface)] p-4"
                >
                  <h3 className="text-sm font-semibold text-[var(--warning-text)]">
                    Top risks to address
                  </h3>
                  <ul className="mt-2 list-disc space-y-2 pl-5 text-sm leading-relaxed">
                    {riskClaims.map((claim, index) => (
                      <li
                        key={`risk-${index}-${claim}`}
                        className="break-words [overflow-wrap:anywhere]"
                      >
                        <ClaimText
                          claim={claim}
                          targetIdByFactId={targetIdByFactId}
                          claimIndex={deliveryClaims.length + index}
                          activeFactId={activeFactId}
                          onCitationClick={handleCitationClick}
                        />
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}
            </div>
          )}

          <div className="mt-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">Cited facts</h3>
              {activeFactId ? (
                <button
                  type="button"
                  onClick={() => clearCitation(true)}
                  className="inline-flex min-h-7 items-center gap-1 rounded-md border border-[var(--control-border)] bg-[var(--surface)] px-2 text-xs font-medium text-[var(--foreground)] hover:bg-[var(--surface-subtle)]"
                >
                  <X aria-hidden="true" size={14} />
                  Clear highlight
                </button>
              ) : null}
            </div>

            {citationItems.length === 0 ? (
              <div className="mt-3 flex items-center gap-2 rounded-lg border border-dashed border-[var(--border)] px-3 py-3 text-sm">
                <FileText
                  aria-hidden="true"
                  size={16}
                  className="muted shrink-0"
                />
                <p className="muted">No facts were cited in this summary.</p>
              </div>
            ) : (
              <ul className="mt-3 space-y-2" data-testid="citations-list">
                {citationItems.map(({ citation, targetId }) => {
                  const isActive = activeFactId === citation.fact_id;
                  return (
                    <li
                      key={citation.fact_id}
                      id={targetId}
                      ref={(node) => {
                        if (node) {
                          citationRefs.current.set(citation.fact_id, node);
                        } else {
                          citationRefs.current.delete(citation.fact_id);
                        }
                      }}
                      tabIndex={-1}
                      data-highlighted={isActive ? "true" : undefined}
                      className={`scroll-mt-6 break-words rounded-lg border px-3 py-2.5 text-sm leading-relaxed transition-colors duration-150 [overflow-wrap:anywhere] focus:outline focus:outline-2 focus:outline-[var(--primary)] target:border-[var(--primary)] target:bg-[var(--primary-soft)] target:ring-2 target:ring-[var(--primary)] ${
                        isActive
                          ? "border-[var(--primary)] bg-[var(--primary-soft)] ring-2 ring-[var(--primary)]"
                          : "border-[var(--border)] bg-[var(--surface)]"
                      }`}
                    >
                      <span className="font-semibold tabular-nums text-[var(--primary)]">
                        [{citation.fact_id}]
                      </span>{" "}
                      {citation.text}
                    </li>
                  );
                })}
              </ul>
            )}

            <p className="muted mt-4 text-xs leading-relaxed">
              This brief only interprets team facts computed from repository
              metadata. It never names a person and uses fixed team-metric
              sentences when AI writing is unavailable.
            </p>
          </div>
        </Card>

        <FactsQaPanel key={slug} slug={slug} />
      </div>
    </div>
  );
}

export function WeeklySummaryView(): React.JSX.Element {
  return (
    <RequireTenant header={<SummaryHeader />}>
      {({ slug }) => <WeeklySummaryContent key={slug} slug={slug} />}
    </RequireTenant>
  );
}
