"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { Loading, Shape } from "@/shared/components/ui/Loading";
import { useApi } from "@/shared/api/useApi";
import type { AuditEntry, AuditVerifyPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { Notice } from "@/shared/components/ui/Notice";
import { Button } from "@/shared/components/ui/Button";
import { Badge, type BadgeTone } from "@/shared/components/ui/Badge";
import { auditActionName, auditResourceName } from "@/shared/lib/labels";

/** One plain sentence per reason `AuditService.verify` can return. */
const INVALID_REASONS: Record<string, string> = {
  "checkpoint entry is missing":
    "The entry that the latest checkpoint points to is missing.",
  "checkpoint entry tenant mismatch":
    "The latest checkpoint points to an entry from another workspace.",
  "checkpoint hash mismatch":
    "The latest checkpoint does not match the entry it points to.",
  "prev_hash mismatch": "An entry does not link to the entry before it.",
  "seq mismatch": "The entry numbering has a gap or is out of order.",
  "entry hash mismatch":
    "The contents of an entry no longer match its fingerprint.",
  "checkpoint anchor missing":
    "The separate copy of the checkpoint is missing.",
  "checkpoint anchor unreadable":
    "The separate copy of the checkpoint could not be read.",
  "checkpoint anchor mismatch":
    "The latest checkpoint does not match its separate copy.",
};

/** Reasons the server can only give after every entry has passed. */
const COPY_NOT_COMPARED = new Set([
  "checkpoint anchor missing",
  "checkpoint anchor unreadable",
]);

function verdict(data: AuditVerifyPayload & { anchor?: string }): {
  label: string;
  tone: BadgeTone;
  meaning: string;
  limits: string;
} {
  if (data.reason === "empty chain") {
    return {
      label: "Nothing to verify yet",
      tone: "neutral",
      meaning:
        "The audit log for this workspace has no entries, so there was nothing to check.",
      limits: "This is not a passed check.",
    };
  }
  if (data.valid === true) {
    // Checkpoints exist only at entry 1 and every 1,000th, and entry hashes are
    // unkeyed: a valid result cannot show that later entries are untouched.
    const copied = data.anchor === "verified";
    return {
      label: "Chain valid",
      tone: "success",
      meaning: `Each entry matches its own fingerprint and links to the one before it, and the entry named by the latest checkpoint has the hash recorded there.${copied ? " The checkpoint also matches a copy kept in a separate file." : ""}`,
      limits: `Checkpoints are written only at the first entry and after every 1,000 entries, so someone with database access could change or remove later entries without this check noticing. It also does not prove that every action was recorded.${
        copied
          ? " The copy covers only the checkpoint, not later entries."
          : data.anchor === "not_configured"
            ? " No separate copy of the checkpoint is set up, so someone with database access could also rewrite the checkpoint."
            : ""
      }`,
    };
  }
  if (data.valid === false) {
    const reason = data.reason ?? "";
    const what =
      INVALID_REASONS[reason] ??
      "The check failed for a reason this page does not recognise.";
    const noCopy = COPY_NOT_COMPARED.has(reason);
    const rest = noCopy
      ? " The entries passed their own checks, but the checkpoint could not be compared with its copy, so this is not a pass."
      : "";
    return {
      label: "Chain invalid",
      tone: "danger",
      meaning: `${what}${rest} Tell the workspace owner.`,
      limits: `${noCopy ? "Without that copy, someone with database access could have rewritten the entries and the checkpoint together without this check noticing. " : ""}The result alone does not show what happened, who did it or why.`,
    };
  }
  return {
    label: "Unknown",
    tone: "warning",
    meaning:
      "There is no checkpoint to compare the entries with, so they were not checked. A checkpoint is normally written with the first entry, so tell the workspace owner.",
    limits: "This is neither a pass nor a failure.",
  };
}

const TIME_FORMAT = new Intl.DateTimeFormat("en-US", {
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZone: "UTC",
  timeZoneName: "short",
});

function AuditTime({ value }: { value: string }): React.ReactNode {
  // The server stores UTC; a value without a zone must not be read as local.
  const date = new Date(
    /(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`,
  );
  if (Number.isNaN(date.getTime())) return value;
  return <time dateTime={value}>{TIME_FORMAT.format(date)}</time>;
}

/** Retry that keeps focus on failure and moves it to the heading on success. */
function useRetryFocus(state: {
  loading: boolean;
  error: string | null;
  reload: () => void;
}) {
  const { loading, error, reload } = state;
  const buttonRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const pendingRef = useRef(false);

  useEffect(() => {
    if (!pendingRef.current || loading) return;
    pendingRef.current = false;
    // Only when focus was lost with the button: never pull the user back.
    if (document.activeElement !== document.body) return;
    if (error) {
      buttonRef.current?.focus();
    } else {
      headingRef.current?.focus();
    }
  }, [error, loading]);

  function retry(): void {
    pendingRef.current = true;
    reload();
  }

  return { buttonRef, headingRef, retry };
}

function TransparencyContent({ slug }: { slug: string }): React.JSX.Element {
  const verify = useApi<AuditVerifyPayload>(
    `/api/v1/tenants/${slug}/audit/verify`,
  );
  const log = useApi<AuditEntry[]>(`/api/v1/tenants/${slug}/audit?limit=20`);
  const {
    buttonRef: verifyButtonRef,
    headingRef: verifyHeadingRef,
    retry: retryVerify,
  } = useRetryFocus(verify);
  const {
    buttonRef: logButtonRef,
    headingRef: logHeadingRef,
    retry: retryLog,
  } = useRetryFocus(log);
  const result = verify.data ? verdict(verify.data) : null;

  useEffect(() => {
    if (window.location.hash !== "#audit-verification") return;
    const heading = verifyHeadingRef.current;
    if (!heading) return;
    heading.scrollIntoView?.({ block: "start" });
    heading.focus({ preventScroll: true });
  }, [verifyHeadingRef]);

  return (
    <div className="space-y-6">
      <Panel>
        <h2
          id="audit-verification"
          ref={verifyHeadingRef}
          tabIndex={-1}
          className="scroll-mt-6 text-base font-semibold"
        >
          Audit log check
        </h2>
        {verify.loading ? (
          <Loading label="Checking the audit log…" className="mt-3 space-y-3">
            <Shape className="h-6 w-24" />
            <Shape className="h-48 max-w-[72ch] sm:h-32 lg:h-20 xl:h-10" />
            <Shape className="h-8 w-40" />
          </Loading>
        ) : verify.error ? (
          <div className="mt-3 space-y-3">
            <Notice tone="danger">
              <p role="alert">{verify.error}</p>
            </Notice>
            <Button ref={verifyButtonRef} type="button" onClick={retryVerify}>
              Retry
            </Button>
          </div>
        ) : result ? (
          // From lg on two columns. The order in the document stays: the
          // limits are read before the details.
          <div className="mt-3 grid gap-x-8 gap-y-3 text-sm lg:grid-cols-2 lg:grid-rows-[auto_auto_1fr] lg:items-start">
            <p className="lg:col-start-1">
              <Badge tone={result.tone} data-testid="audit-verdict">
                {result.label}
              </Badge>
            </p>
            <div className="contents" data-testid="audit-meaning">
              <p className="max-w-[72ch] lg:col-start-1">{result.meaning}</p>
              <div className="max-w-[72ch] lg:col-start-2 lg:row-span-3 lg:row-start-1">
                <h3 className="font-semibold">
                  What this check does not cover
                </h3>
                <p className="muted">{result.limits}</p>
              </div>
            </div>
            <details className="lg:col-start-1">
              <summary className="min-h-10 cursor-pointer py-2.5 font-semibold sm:min-h-8 sm:py-1">
                Technical details
              </summary>
              <dl className="mt-1 grid grid-cols-1 gap-x-4 sm:grid-cols-[max-content_minmax(0,1fr)]">
                <dt className="muted">Reason</dt>
                <dd className="break-words">
                  {verify.data?.reason || "None given"}
                </dd>
                <dt className="muted">Entries checked</dt>
                {/* The server counts only for a check that passed. */}
                <dd className="tabular-nums">
                  {verify.data?.valid === true ? (
                    <span data-testid="audit-checked">
                      {verify.data.checked_entries}
                    </span>
                  ) : (
                    "Not counted"
                  )}
                </dd>
                <dt className="muted">Checkpoint</dt>
                <dd className="break-words [overflow-wrap:anywhere]">
                  {verify.data?.checkpoint_id ?? "None"}
                </dd>
              </dl>
            </details>
          </div>
        ) : null}
      </Panel>
      <Panel>
        <h2
          ref={logHeadingRef}
          tabIndex={-1}
          className="text-base font-semibold"
        >
          Recent actions
        </h2>
        {log.loading ? (
          <Loading label="Loading audit entries…" className="mt-3 space-y-3">
            <Shape className="h-12" />
            <Shape className="h-12" />
            <Shape className="h-12" />
            <Shape className="h-12" />
            <Shape className="h-12" />
            <Shape className="h-12" />
          </Loading>
        ) : log.error ? (
          <div className="mt-3 space-y-3">
            <Notice tone="danger">
              <p role="alert">{log.error}</p>
            </Notice>
            <Button ref={logButtonRef} type="button" onClick={retryLog}>
              Retry
            </Button>
          </div>
        ) : log.data && log.data.length > 0 ? (
          <div
            className="mt-3 overflow-x-auto"
            tabIndex={0}
            role="region"
            aria-label="Recent actions"
          >
            {/* The roles keep it a table where CSS stacks the cells. */}
            <table
              role="table"
              className="block w-full text-left sm:table text-sm"
            >
              <caption className="sr-only">Recent actions</caption>
              <thead
                role="rowgroup"
                className="sr-only sm:not-sr-only sm:table-header-group"
              >
                <tr
                  role="row"
                  className="muted border-b border-[var(--border)]"
                >
                  {["When", "Action", "Subject", "Actor (coded)"].map(
                    (heading) => (
                      <th
                        key={heading}
                        role="columnheader"
                        scope="col"
                        className="py-2 pr-4 font-semibold"
                      >
                        {heading}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody role="rowgroup" className="block sm:table-row-group">
                {log.data.map((entry) => (
                  <tr
                    key={entry.id}
                    role="row"
                    className="block border-b border-[var(--border)] py-3 sm:table-row sm:py-0"
                  >
                    <td
                      role="cell"
                      className="muted block whitespace-nowrap text-xs sm:table-cell sm:py-3 sm:pr-4 sm:text-sm"
                    >
                      <AuditTime value={entry.created_at} />
                    </td>
                    <td
                      role="cell"
                      className="block font-semibold sm:table-cell sm:py-3 sm:pr-4 sm:font-normal"
                    >
                      {auditActionName(entry.action)}
                    </td>
                    <td
                      role="cell"
                      className="block break-words sm:table-cell sm:py-3 sm:pr-4"
                    >
                      {auditResourceName(entry.action, entry.resource)}
                    </td>
                    <td role="cell" className="block sm:table-cell sm:py-3">
                      <span className="muted text-xs sm:hidden">Actor </span>
                      {entry.actor_hash.length > 16 ? (
                        <details className="inline-block align-middle font-mono text-xs">
                          <summary className="min-h-10 cursor-pointer py-3 sm:min-h-6 sm:py-1">
                            {`${entry.actor_hash.slice(0, 16)}…`}
                          </summary>
                          <span className="break-all">{entry.actor_hash}</span>
                        </details>
                      ) : (
                        <span className="break-all font-mono text-xs">
                          {entry.actor_hash}
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted mt-3">No audit entries yet.</p>
        )}
        <p className="muted mt-4 text-sm">
          The application only adds audit entries, and links each one to the one
          before it with a fingerprint. Who did something is stored as a coded
          value, never as a raw login. Read the{" "}
          <Link href="/privacy" className="text-[var(--primary)] underline">
            privacy statement
          </Link>
          .
        </p>
      </Panel>
    </div>
  );
}

export function TransparencyView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug }) => <TransparencyContent slug={slug} />}
    </RequireTenant>
  );
}
