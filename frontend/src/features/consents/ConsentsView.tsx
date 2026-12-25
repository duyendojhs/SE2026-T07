"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { CardShape, Loading } from "@/shared/components/ui/Loading";
import { apiGet, apiPost, ApiError } from "@/shared/api/http";
import type { ConsentsPayload, ConsentScopeState } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { formatTimestamp } from "@/shared/lib/format";
import { Button } from "@/shared/components/ui/Button";
import { consentName } from "@/shared/lib/labels";

const SCOPE_INFO: Record<
  string,
  { name: string; description: string; onWithdraw: string; withdrawal?: string }
> = {
  ingestion: {
    name: "repository activity",
    onWithdraw:
      "your other consents are withdrawn, your membership is deactivated, and your pulse answers, login and name are removed from stored activity. The target is 24 hours, which is not guaranteed, and some copies can remain.",
    description:
      "Allows the coach to process your GitHub logins on issues, pull requests, reviews, comments, and commits.",
  },
  contribution_map: {
    name: "contribution map",
    onWithdraw:
      "your row leaves the contribution map, collaboration graph and module readiness at once.",
    description:
      "Shows your raw PR, review, closed-issue, and commit counts on the symmetric contribution map.",
    withdrawal:
      "Your row is removed from the contribution map, graph, and readiness views immediately. Team dashboards, findings, and exports stay available.",
  },
  ai_signal: {
    name: "AI assistance labels",
    onWithdraw:
      "AI assistance labels go off for the whole workspace and stored labels are cleared.",
    description:
      "Shows self-declared AI assistance labels across the workspace. They are on only when every active member has granted this.",
    withdrawal:
      "AI assistance labels are off for the workspace. Stored labels are cleared and findings are checked again without them; large pull requests approved quickly are still reported, without a label. After granting again, labels come back only at the next sync.",
  },
  pulse: {
    name: "weekly pulse",
    onWithdraw: "your past pulse answers are deleted right away.",
    description:
      "Allows you to submit the optional pseudonymous weekly pulse survey. Team aggregates are shown only when at least 3 teammates respond.",
    withdrawal:
      "Your pulse responses are deleted immediately. Team aggregates recompute and may be hidden when fewer than 3 respondents remain. Re-granting does not restore past answers.",
  },
};

// Withdrawals that delete data ask once first. Each line follows
// withdraw_my_consent and execute_member_purge in the backend.
const CONFIRMATIONS: Record<
  string,
  { question: string; effects: React.ReactNode[] }
> = {
  ingestion: {
    question: "Withdraw repository activity consent?",
    effects: [
      <>
        Your pulse answers are deleted, and your login and name are removed from
        stored activity. Some copies can remain; the{" "}
        <Link href="/privacy" className="underline">
          Privacy page
        </Link>{" "}
        says which.
      </>,
      "Your other consents are withdrawn too, and your workspace membership is deactivated.",
      "Granting repository activity again does not bring back deleted data or reactivate your membership.",
    ],
  },
  pulse: {
    question: "Withdraw weekly pulse consent?",
    effects: [
      "Your past pulse answers are deleted right away.",
      "Team results are recalculated and may be hidden.",
      "Granting weekly pulse consent again does not bring the answers back.",
    ],
  },
};

// `granted` marks a message that only holds while the scope is granted.
type Result = { text: string; failed?: boolean; granted?: boolean };

const INGESTION_PURGE: Record<string, Result> = {
  scheduled: {
    text: "Repository activity consent withdrawn. Deletion of your personal data is queued. The target is within 24 hours; it is not guaranteed.",
  },
  completed: {
    text: "Repository activity consent withdrawn. Your personal data has been deleted or anonymized. Some copies can remain.",
  },
  already_purged: {
    text: "Repository activity consent withdrawn. Your personal data was already deleted or anonymized. Some copies can remain.",
  },
  pending_unavailable: {
    text: "Repository activity consent withdrawn, but your data has not been deleted yet: the deletion could not run. It is recorded as pending. Ask your workspace owner to check it.",
    failed: true,
  },
  skipped_regranted: {
    text: "Repository activity consent was granted again before the deletion ran, so nothing was deleted.",
  },
};

function ConsentTime({ value }: { value: string }): React.ReactNode {
  // The server stores UTC; a value without a zone must not be read as local.
  const zoned = /(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`;
  if (Number.isNaN(Date.parse(zoned))) return value;
  return <time dateTime={value}>{formatTimestamp(zoned)}</time>;
}

/** What the withdrawal answer actually says happened. */
function withdrawalResult(
  scope: string,
  body: Record<string, unknown>,
): Result {
  if (body.changed === false) {
    return { text: "This consent was already withdrawn." };
  }
  if (scope === "ingestion") {
    return (
      INGESTION_PURGE[String(body.purge)] ?? {
        text: "Repository activity consent withdrawn. We could not confirm whether your personal data has been deleted. Ask your workspace owner to check.",
        failed: true,
      }
    );
  }
  if (scope === "ai_signal" && body.rules_error) {
    return {
      text: "AI assistance labels are off for the workspace and stored labels are cleared. Findings could not be checked again, so existing findings may still show a label.",
      failed: true,
    };
  }
  return { text: SCOPE_INFO[scope]?.withdrawal ?? "Consent withdrawn." };
}

// The server's own text is written for developers, so it is never shown.
const REFUSED: Record<number, string> = {
  401: "your session has ended. Sign in again.",
  403: "you are not allowed to change this consent.",
  429: "there were too many requests. Wait a moment and try again.",
};

/** Only a 4xx answer is certain to have changed nothing. */
function failureResult(reason: unknown): Result {
  const status = reason instanceof ApiError ? reason.status : 0;
  return {
    text:
      status >= 400 && status < 500
        ? `Nothing changed: ${REFUSED[status] ?? "the request was not accepted."}`
        : "We could not tell whether the change was saved; check this consent before trying again.",
    failed: true,
  };
}

function loadError(reason: unknown): string {
  const status = reason instanceof ApiError ? reason.status : 0;
  if (status === 401) return "Your session has ended. Sign in again.";
  if (status === 403) return "You are not allowed to see these consents.";
  if (status === 429) {
    return "There were too many requests. Wait a moment and try again.";
  }
  return "Your consents could not be loaded. Try again in a moment.";
}

function ResultLine({
  scope,
  result,
}: {
  scope: string;
  result: Result | undefined;
}): React.JSX.Element {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (result) ref.current?.scrollIntoView?.({ block: "nearest" });
  }, [result]);
  return (
    <p
      ref={ref}
      role="status"
      data-testid={`result-${scope}`}
      className={`text-sm ${result ? "mt-2" : ""} ${result?.failed ? "text-[var(--danger-text)]" : ""}`}
    >
      {result?.text}
    </p>
  );
}

// The message is removed while a retry runs, so the same failure is announced
// again when it comes back.
function LoadFailure({
  message,
  onRetry,
}: {
  message: string;
  onRetry: () => void;
}): React.JSX.Element {
  const retrying = message === "";
  return (
    <>
      {retrying ? (
        <p role="status">Retrying…</p>
      ) : (
        <p role="alert" className="break-words">
          {message}
        </p>
      )}
      <Button
        type="button"
        aria-disabled={retrying || undefined}
        onClick={retrying ? undefined : onRetry}
        className="mt-3"
      >
        Retry
      </Button>
    </>
  );
}

function ConfirmWithdrawal({
  scope,
  onConfirm,
  onCancel,
}: {
  scope: string;
  onConfirm: () => void;
  onCancel: () => void;
}): React.JSX.Element {
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  const { question, effects } = CONFIRMATIONS[scope]!;
  useEffect(() => ref.current?.focus(), []);
  return (
    <div
      ref={ref}
      role="group"
      tabIndex={-1}
      aria-labelledby={`${id}-question`}
      aria-describedby={`${id}-effects`}
      onKeyDown={(event) => {
        if (event.key === "Escape") onCancel();
      }}
      className="mt-3 rounded-lg border border-[var(--danger)] bg-[var(--danger-soft)] p-3 text-sm"
    >
      <p id={`${id}-question`} className="font-semibold">
        {question}
      </p>
      <ul id={`${id}-effects`} className="mt-2 list-disc space-y-1 pl-5">
        {effects.map((effect, index) => (
          <li key={index}>{effect}</li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap gap-3">
        <Button type="button" variant="danger" onClick={onConfirm}>
          Confirm withdrawal
        </Button>
        <Button type="button" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function ConsentsContent({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const [scopes, setScopes] = useState<ConsentScopeState[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, Result>>({});
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [nonce, setNonce] = useState(0);
  const [confirming, setConfirming] = useState<string | null>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const toggleRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const headingRef = useRef<HTMLHeadingElement>(null);
  const retried = useRef(false);
  // The row of the latest change: a failed refresh is reported there.
  const [changed, setChanged] = useState<string | null>(null);
  const readOnly = role === "viewer";

  useEffect(() => {
    let active = true;
    apiGet<ConsentsPayload>(`/api/v1/tenants/${slug}/me/consents`)
      .then((payload) => {
        if (!active) return;
        const ended = payload.scopes
          .filter((state) => !state.granted)
          .map((state) => state.scope);
        // The ingestion purge withdraws other scopes. Their confirmations and
        // grant messages no longer apply.
        for (const scope of ended) {
          const toggle = toggleRefs.current[scope];
          // Keep focus in the row when its button and confirmation go away.
          if (toggle?.closest("li")?.contains(document.activeElement)) {
            toggle.focus();
          }
        }
        setConfirming((open) => (open && ended.includes(open) ? null : open));
        setResults((all) =>
          Object.fromEntries(
            Object.entries(all).filter(
              ([scope, result]) => !(result.granted && ended.includes(scope)),
            ),
          ),
        );
        setScopes(payload.scopes);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setError(loadError(reason));
      });
    return () => {
      active = false;
    };
  }, [slug, nonce]);

  // The Retry button is gone once the list loads; give focus a new place.
  useEffect(() => {
    if (error !== null || !retried.current) return;
    retried.current = false;
    if (document.activeElement !== document.body) return;
    const row = changed ? toggleRefs.current[changed] : headingRef.current;
    row?.focus();
  }, [error, changed]);

  // An empty error means that a load is running after a failed one.
  function reload(): void {
    setError((current) => (current === null ? null : ""));
    setNonce((value) => value + 1);
  }

  function refreshAfter(scope: string): void {
    setChanged(scope);
    reload();
  }

  function retry(): void {
    retried.current = true;
    reload();
  }

  function markBusy(scope: string, value: boolean): void {
    setBusy((all) => ({ ...all, [scope]: value }));
  }

  function report(scope: string, result: Result | undefined): void {
    setResults((all) => {
      const next = { ...all };
      if (result) next[scope] = result;
      else delete next[scope];
      return next;
    });
  }

  // A saved change shows at once: the reload may be slow or fail.
  function save(scope: string, change: Partial<ConsentScopeState>): void {
    setScopes(
      (all) =>
        all?.map((state) =>
          state.scope === scope ? { ...state, ...change } : state,
        ) ?? null,
    );
  }

  async function grant(scope: string): Promise<void> {
    markBusy(scope, true);
    report(scope, undefined);
    try {
      const saved = await apiPost<ConsentScopeState>(
        `/api/v1/tenants/${slug}/me/consents`,
        { scope },
      );
      save(scope, saved);
      report(scope, {
        text: "Consent granted. You can withdraw it at any time; every change is audited.",
        granted: true,
      });
      refreshAfter(scope);
    } catch (reason) {
      report(scope, failureResult(reason));
      refreshAfter(scope);
    } finally {
      markBusy(scope, false);
    }
  }

  async function withdraw(scope: string): Promise<void> {
    markBusy(scope, true);
    report(scope, undefined);
    // The Withdraw button goes away, so keep focus on the row's checkbox.
    toggleRefs.current[scope]?.focus();
    try {
      const body = await apiPost<Record<string, unknown>>(
        `/api/v1/tenants/${slug}/me/consents/${scope}/withdraw`,
      );
      // "skipped_regranted" means the scope is granted again.
      if (body.purge !== "skipped_regranted") {
        save(scope, {
          granted: false,
          withdrawn_at: (body.withdrawn_at as string | null) ?? null,
        });
      }
      report(scope, withdrawalResult(scope, body));
      refreshAfter(scope);
    } catch (reason) {
      report(scope, failureResult(reason));
      refreshAfter(scope);
    } finally {
      markBusy(scope, false);
    }
  }

  function askOrWithdraw(scope: string, opener: HTMLElement): void {
    if (!CONFIRMATIONS[scope]) {
      void withdraw(scope);
      return;
    }
    openerRef.current = opener;
    setConfirming(scope);
  }

  if (error !== null && scopes === null) {
    return (
      <Panel>
        <LoadFailure message={error} onRetry={retry} />
      </Panel>
    );
  }
  if (scopes === null)
    return (
      <Loading label="Loading consents…" className="space-y-4">
        <CardShape body="h-24" />
        <CardShape body="h-24" />
        <CardShape body="h-24" />
        <CardShape body="h-24" />
      </Loading>
    );

  const stale =
    error === null ? null : (
      <LoadFailure
        message={
          error && "The list could not be refreshed and may be out of date."
        }
        onRetry={retry}
      />
    );

  return (
    <div className="space-y-6">
      {changed === null && stale ? <Panel>{stale}</Panel> : null}
      <Panel>
        <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
          My consents
        </h2>
        <p className="muted mt-2 text-sm">Nothing is consented by default.</p>
        <ul className="mt-4 space-y-3">
          {scopes.map((state) => {
            const info = SCOPE_INFO[state.scope];
            const running = busy[state.scope] === true;
            return (
              <li
                key={state.scope}
                className="rounded-lg border border-[var(--border)] p-4"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    {/* Only the title toggles: text is often touched to scroll. */}
                    <label
                      htmlFor={`consent-${state.scope}`}
                      className="block cursor-pointer font-semibold"
                    >
                      {consentName(state.scope)}
                    </label>
                    <div id={`consent-${state.scope}-about`}>
                      <p className="muted mt-1 text-sm">{info?.description}</p>
                      {info ? (
                        <p className="muted mt-1 text-sm">
                          If you withdraw: {info.onWithdraw}
                        </p>
                      ) : null}
                    </div>
                  </div>
                  <input
                    id={`consent-${state.scope}`}
                    aria-describedby={`consent-${state.scope}-about`}
                    type="checkbox"
                    className="h-6 w-6 shrink-0 accent-[var(--primary)] aria-disabled:opacity-50"
                    checked={state.granted}
                    disabled={readOnly}
                    aria-disabled={running || undefined}
                    aria-label={consentName(state.scope)}
                    ref={(node) => {
                      toggleRefs.current[state.scope] = node;
                    }}
                    onChange={(event) => {
                      if (running) return;
                      if (event.target.checked) void grant(state.scope);
                      else askOrWithdraw(state.scope, event.target);
                    }}
                  />
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <span className="muted text-xs" data-testid="consent-state">
                    {state.granted ? (
                      <>
                        Granted
                        {state.granted_at ? (
                          <>
                            {" at "}
                            <ConsentTime value={state.granted_at} />
                          </>
                        ) : null}
                      </>
                    ) : state.withdrawn_at ? (
                      <>
                        {"Withdrawn at "}
                        <ConsentTime value={state.withdrawn_at} />
                      </>
                    ) : (
                      "Not granted"
                    )}
                  </span>
                  {state.granted ? (
                    <Button
                      type="button"
                      disabled={readOnly}
                      aria-disabled={running || undefined}
                      onClick={(event) => {
                        if (!running) {
                          askOrWithdraw(state.scope, event.currentTarget);
                        }
                      }}
                    >
                      Withdraw {info?.name ?? "this consent"}
                    </Button>
                  ) : null}
                </div>
                {confirming === state.scope ? (
                  <ConfirmWithdrawal
                    scope={state.scope}
                    onConfirm={() => {
                      setConfirming(null);
                      void withdraw(state.scope);
                    }}
                    onCancel={() => {
                      setConfirming(null);
                      openerRef.current?.focus();
                    }}
                  />
                ) : null}
                <ResultLine scope={state.scope} result={results[state.scope]} />
                {changed === state.scope && stale ? (
                  <div className="mt-3 text-sm">{stale}</div>
                ) : null}
              </li>
            );
          })}
        </ul>
        {readOnly ? (
          <p className="muted mt-4 text-sm">
            Viewers can review consent states but cannot change them.
          </p>
        ) : null}
      </Panel>
    </div>
  );
}

export function ConsentsView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => <ConsentsContent slug={slug} role={me.role} />}
    </RequireTenant>
  );
}
