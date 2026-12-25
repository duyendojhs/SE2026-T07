"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { useApi } from "@/shared/api/useApi";
import type { AuditEntry, AuditVerifyPayload } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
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

function verdict(data: AuditVerifyPayload & { anchor?: string }): {
  label: string;
  tone: string;
  meaning: string;
} {
  if (data.reason === "empty chain") {
    return {
      label: "Nothing to verify yet",
      tone: "bg-slate-100 text-slate-900",
      meaning:
        "The audit log for this workspace has no entries, so there was nothing to check. This is not a passed check.",
    };
  }
  if (data.valid === true) {
    // Checkpoints exist only at entry 1 and every 1,000th, and entry hashes are
    // unkeyed: a valid result cannot show that later entries are untouched.
    const copy =
      data.anchor === "verified"
        ? " The checkpoint also matches a copy kept in a separate file. The copy covers only the checkpoint, not later entries."
        : data.anchor === "not_configured"
          ? " No separate copy of the checkpoint is set up, so someone with database access could also rewrite the checkpoint."
          : "";
    return {
      label: "Chain valid",
      tone: "bg-emerald-100 text-emerald-900",
      meaning: `Each entry matches its own fingerprint and links to the one before it, and the entry named by the latest checkpoint has the hash recorded there. Checkpoints are written only at the first entry and after every 1,000 entries, so someone with database access could change or remove later entries without this check noticing. It also does not prove that every action was recorded.${copy}`,
    };
  }
  if (data.valid === false) {
    const what =
      INVALID_REASONS[data.reason ?? ""] ??
      "The check failed for a reason this page does not recognise.";
    return {
      label: "Chain invalid",
      tone: "bg-red-100 text-red-900",
      meaning: `${what} The result alone does not show what happened, who did it or why. Tell the workspace owner.`,
    };
  }
  return {
    label: "Unknown",
    tone: "bg-amber-100 text-amber-900",
    meaning:
      "There is no checkpoint to compare the entries with, so they were not checked: this is neither a pass nor a failure. A checkpoint is normally written with the first entry, so tell the workspace owner.",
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
          className="scroll-mt-6 text-xl font-semibold"
        >
          Audit chain verification
        </h2>
        {verify.loading ? (
          <p role="status" className="mt-3">
            Verifying audit chain…
          </p>
        ) : verify.error ? (
          <div role="alert" className="mt-3 space-y-3">
            <p>{verify.error}</p>
            <button
              ref={verifyButtonRef}
              type="button"
              onClick={retryVerify}
              className="rounded border border-[var(--border)] px-4 py-2 text-sm"
            >
              Retry
            </button>
          </div>
        ) : result ? (
          <div className="mt-3 space-y-2 text-sm">
            <p>
              <span
                className={`rounded px-2 py-1 text-xs font-semibold ${result.tone}`}
                data-testid="audit-verdict"
              >
                {result.label}
              </span>
            </p>
            <p className="max-w-[72ch]" data-testid="audit-meaning">
              {result.meaning}
            </p>
            {/* A count is only a finding when entries were actually checked. */}
            {verify.data?.valid === true &&
            verify.data.reason !== "empty chain" ? (
              <p>
                Checked entries:{" "}
                <strong data-testid="audit-checked">
                  {verify.data.checked_entries}
                </strong>
              </p>
            ) : null}
            {/* The sentence above covers every reason this page knows. */}
            {verify.data?.valid === false &&
            !Object.hasOwn(INVALID_REASONS, verify.data.reason ?? "") ? (
              <p className="muted break-words">
                Reported reason: {verify.data.reason?.replace(/_/g, " ")}
              </p>
            ) : null}
            {verify.data?.checkpoint_id ? (
              <p className="muted break-words [overflow-wrap:anywhere]">
                Latest checkpoint: {verify.data.checkpoint_id}
              </p>
            ) : null}
          </div>
        ) : null}
      </Panel>
      <Panel>
        <h2 ref={logHeadingRef} tabIndex={-1} className="text-xl font-semibold">
          Recent audit entries
        </h2>
        {log.loading ? (
          <p role="status" className="mt-3">
            Loading audit entries…
          </p>
        ) : log.error ? (
          <div role="alert" className="mt-3 space-y-3">
            <p>{log.error}</p>
            <button
              ref={logButtonRef}
              type="button"
              onClick={retryLog}
              className="rounded border border-[var(--border)] px-4 py-2 text-sm"
            >
              Retry
            </button>
          </div>
        ) : log.data && log.data.length > 0 ? (
          <div
            className="mt-3 overflow-x-auto"
            tabIndex={0}
            role="region"
            aria-label="Recent audit entries"
          >
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-[var(--border)]">
                  <th scope="col" className="py-2 pr-4">
                    When
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    Action
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    Resource
                  </th>
                  <th scope="col" className="py-2 pr-4">
                    Actor (coded)
                  </th>
                </tr>
              </thead>
              <tbody>
                {log.data.map((entry) => (
                  <tr
                    key={entry.id}
                    className="border-b border-[var(--border)]"
                  >
                    <td className="whitespace-nowrap py-2 pr-4">
                      <AuditTime value={entry.created_at} />
                    </td>
                    <td className="py-2 pr-4">
                      {auditActionName(entry.action)}
                    </td>
                    <td className="py-2 pr-4">
                      {auditResourceName(entry.action, entry.resource)}
                    </td>
                    <td className="py-2 pr-4 font-mono text-xs">
                      {entry.actor_hash.length > 16
                        ? `${entry.actor_hash.slice(0, 16)}…`
                        : entry.actor_hash}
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
