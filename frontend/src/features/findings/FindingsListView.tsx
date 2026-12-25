"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { CardShape, Loading, Shape } from "@/shared/components/ui/Loading";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Button } from "@/shared/components/ui/Button";
import { EmptyState } from "@/shared/components/ui/EmptyState";
import { Notice } from "@/shared/components/ui/Notice";
import { Panel } from "@/shared/components/ui/Panel";
import { ruleName, severityName, findingStatusName } from "@/shared/lib/labels";
import { FindingCard } from "./FindingCard";
import { useAcknowledge } from "./useAcknowledge";

// backend/app/rules/definitions
const RULE_IDS = [
  "module_coverage_risk",
  "review_concentration",
  "review_latency",
  "review_too_fast",
  "stale_issue",
  "stale_pr",
  "wip_limit",
];
const FILTERS: Record<string, string[]> = {
  rule: RULE_IDS,
  severity: ["critical", "high", "warning", "medium", "low", "info"],
  status: ["open", "acknowledged", "resolved"],
};
/** The API returns at most this many findings. */
const LIST_LIMIT = 200;
/** A kind with more findings than this starts closed. */
const GROUP_PREVIEW = 3;

/** The known filter values of a query; anything else is dropped. */
function filterQuery(search: Pick<URLSearchParams, "get"> | null): string {
  const known = new URLSearchParams();
  for (const [key, values] of Object.entries(FILTERS)) {
    const value = search?.get(key);
    if (value && values.includes(value)) known.set(key, value);
  }
  return known.toString();
}

// The address holds the filters, so Back and reload keep them. replaceState adds
// no history entry and moves neither focus nor scroll.
function showFilters(values: Record<string, string>): void {
  const query = filterQuery(new URLSearchParams(values));
  window.history.replaceState(
    null,
    "",
    query ? `?${query}` : window.location.pathname,
  );
}

/** The list request names the kind `rule_id`; the address says `rule`. */
function listPath(slug: string, query: string): string {
  const params = new URLSearchParams(query);
  const rule = params.get("rule");
  if (rule) {
    params.delete("rule");
    params.set("rule_id", rule);
  }
  const request = params.toString();
  return `/api/v1/tenants/${slug}/findings${request ? `?${request}` : ""}`;
}

/** Findings of one kind together, in the order the API first names each kind. */
function byKind(findings: Finding[]): [string, Finding[]][] {
  const groups = new Map<string, Finding[]>();
  for (const finding of findings) {
    const group = groups.get(finding.rule_id);
    if (group) group.push(finding);
    else groups.set(finding.rule_id, [finding]);
  }
  return [...groups];
}

function FindingsListContent({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const query = filterQuery(useSearchParams());
  const filters = new URLSearchParams(query);
  const rule = filters.get("rule") ?? "";
  const severity = filters.get("severity") ?? "";
  const status = filters.get("status") ?? "";
  const kindRef = useRef<HTMLSelectElement>(null);
  const severityRef = useRef<HTMLSelectElement>(null);
  const statusRef = useRef<HTMLSelectElement>(null);
  const retryRef = useRef<HTMLButtonElement>(null);
  const pendingRetryFocusRef = useRef(false);
  const { data, error, loading, reload } = useApi<Finding[]>(
    listPath(slug, query),
  );
  const actions = useAcknowledge(slug, data);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const links = useRef(new Map<string, HTMLAnchorElement>());
  const canAct = role === "owner" || role === "member";

  function choose(values: Record<string, string>): void {
    pendingRetryFocusRef.current = false;
    showFilters({ rule, severity, status, ...values });
  }

  async function acknowledge(id: string): Promise<void> {
    const updated = await actions.acknowledge(id);
    // The button is gone; move focus only if nothing else has taken it.
    if (updated && document.activeElement === document.body) {
      links.current.get(id)?.focus();
    }
  }

  useEffect(() => {
    if (loading || !pendingRetryFocusRef.current) return;
    pendingRetryFocusRef.current = false;
    if (error) {
      retryRef.current?.focus();
    } else {
      severityRef.current?.focus();
    }
  }, [loading, error]);

  const statusMessage = loading
    ? "Loading findings…"
    : error || !data
      ? ""
      : data.length === 0
        ? query
          ? "0 findings match the selected filters."
          : "0 findings detected yet."
        : query
          ? `${data.length} finding${data.length === 1 ? "" : "s"} matching selected filters.`
          : `${data.length} finding${data.length === 1 ? "" : "s"}.`;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-40 flex-1 text-sm font-semibold">
          Kind
          <select
            ref={kindRef}
            id="findings-kind"
            className="surface mt-2 block h-10 w-full rounded-lg border border-[var(--control-border)] px-3"
            value={rule}
            onChange={(event) => choose({ rule: event.target.value })}
          >
            <option value="">All kinds</option>
            {RULE_IDS.map((id) => (
              <option key={id} value={id}>
                {ruleName(id)}
              </option>
            ))}
          </select>
        </label>
        <label className="min-w-40 flex-1 text-sm font-semibold">
          Severity
          <select
            ref={severityRef}
            id="findings-severity"
            className="surface mt-2 block h-10 w-full rounded-lg border border-[var(--control-border)] px-3"
            value={severity}
            onChange={(event) => choose({ severity: event.target.value })}
          >
            <option value="">All severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="warning">Warning</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
            <option value="info">Info</option>
          </select>
        </label>
        <label className="min-w-40 flex-1 text-sm font-semibold">
          Status
          <select
            ref={statusRef}
            id="findings-status"
            className="surface mt-2 block h-10 w-full rounded-lg border border-[var(--control-border)] px-3"
            value={status}
            onChange={(event) => choose({ status: event.target.value })}
          >
            <option value="">All statuses</option>
            <option value="open">Open</option>
            <option value="acknowledged">Acknowledged</option>
            <option value="resolved">Resolved</option>
          </select>
        </label>
        <Button
          type="button"
          disabled={!query}
          className="h-10"
          onClick={() => {
            kindRef.current?.focus();
            choose({ rule: "", severity: "", status: "" });
          }}
        >
          Clear filters
        </Button>
      </div>
      {rule || severity || status ? (
        <div className="flex flex-wrap gap-2">
          {[
            {
              key: "rule",
              name: rule ? ruleName(rule) : "",
            },
            {
              key: "severity",
              name: severity ? severityName(severity) : "",
            },
            {
              key: "status",
              name: status ? findingStatusName(status) : "",
            },
          ]
            .filter((chip) => chip.name)
            .map((chip) => (
              <Button
                key={chip.key}
                type="button"
                aria-label={`Remove filter: ${chip.name}`}
                onClick={() => {
                  const selects = {
                    rule: kindRef,
                    severity: severityRef,
                    status: statusRef,
                  };
                  selects[chip.key as keyof typeof selects].current?.focus();
                  choose({ [chip.key]: "" });
                }}
                className="rounded-full"
              >
                {chip.name}
                <svg aria-hidden="true" viewBox="0 0 16 16" className="h-3 w-3">
                  <path
                    d="M4 4l8 8M12 4l-8 8"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                  />
                </svg>
              </Button>
            ))}
        </div>
      ) : null}
      <p role="status" aria-live="polite" className="sr-only">
        {actions.message || statusMessage}
      </p>
      {loading ? (
        <Loading label="Loading findings…" announce={false}>
          <Shape className="h-5 w-40" />
          <CardShape body="h-32" />
          <CardShape body="h-32" />
          <CardShape body="h-32" />
        </Loading>
      ) : error ? (
        <Panel>
          <Notice tone="danger">
            <p role="alert">{error}</p>
          </Notice>
          <Button
            ref={retryRef}
            type="button"
            onClick={() => {
              pendingRetryFocusRef.current = true;
              reload();
            }}
            className="mt-4"
          >
            Retry
          </Button>
        </Panel>
      ) : !data ? (
        <Panel>No findings data.</Panel>
      ) : data.length === 0 ? (
        <EmptyState
          title={
            query
              ? "No findings match the selected filters."
              : "No findings have been detected yet."
          }
        />
      ) : (
        <div className="space-y-6">
          {data.length >= LIST_LIMIT ? (
            <Notice tone="warning">
              Only the first {LIST_LIMIT} findings are shown. Use the filters to
              narrow the list.
            </Notice>
          ) : null}
          {byKind(data).map(([kind, findings]) => {
            const all = open[kind] || findings.length <= GROUP_PREVIEW;
            const shown = all ? findings : findings.slice(0, GROUP_PREVIEW);
            return (
              <section key={kind} aria-labelledby={`kind-${kind}`}>
                <h2
                  id={`kind-${kind}`}
                  className="text-base font-semibold tabular-nums"
                >
                  {ruleName(kind)} ({findings.length})
                </h2>
                <ul className="mt-3 space-y-3">
                  {shown.map((item) => {
                    const finding = actions.latest(item);
                    return (
                      <li key={finding.id}>
                        <FindingCard
                          finding={finding}
                          href={`/findings/${finding.id}${query ? `?${query}` : ""}`}
                          canAct={canAct}
                          busy={actions.busy[finding.id] ?? false}
                          error={actions.errors[finding.id]}
                          linkRef={(node) => {
                            if (node) links.current.set(finding.id, node);
                            else links.current.delete(finding.id);
                          }}
                          onAcknowledge={() => void acknowledge(finding.id)}
                        />
                      </li>
                    );
                  })}
                </ul>
                {findings.length > GROUP_PREVIEW ? (
                  <Button
                    type="button"
                    aria-expanded={all}
                    onClick={() =>
                      setOpen((previous) => ({ ...previous, [kind]: !all }))
                    }
                    className="mt-3"
                  >
                    {all ? "Show fewer" : `Show all ${findings.length}`}
                  </Button>
                ) : null}
              </section>
            );
          })}
          <p className="muted text-sm">
            Findings are team-, repo-, or module-level. They never name an
            individual or carry a per-person score.
          </p>
        </div>
      )}
    </div>
  );
}

export function FindingsListView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => <FindingsListContent slug={slug} role={me.role} />}
    </RequireTenant>
  );
}
