"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { apiGet, apiPost, ApiError } from "@/shared/api/http";
import type { ConsentsPayload, ConsentScopeState } from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";

const SCOPE_INFO: Record<
  string,
  { title: string; description: string; withdrawal: string }
> = {
  ingestion: {
    title: "Ingestion (a) — process my metadata",
    description:
      "Allows the coach to process your GitHub logins on issues, pull requests, reviews, comments, and commits.",
    withdrawal:
      "Personal data purge requested. Deletion/anonymization completes within 24 hours (worker job, with the daily retention sweep as a backstop).",
  },
  contribution_map: {
    title: "Contribution map (b) — show my raw activity counts",
    description:
      "Shows your raw PR, review, closed-issue, and commit counts on the symmetric contribution map.",
    withdrawal:
      "Your row is removed from the contribution map, graph, and readiness views immediately. Team dashboards, findings, and exports stay available.",
  },
  ai_signal: {
    title: "AI signal annotation (c) — workspace flag",
    description:
      "Workspace-wide flag for self-declared AI annotations. It is on only when every active member holds this grant.",
    withdrawal:
      "The workspace AI flag is off. Stored AI signals are cleared and rules rerun without annotations; review_too_fast still fires without an AI annotation. Re-granting does not backfill until the next sync.",
  },
  pulse: {
    title: "Pulse survey (d) — separate weekly check-in",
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
    question: "Withdraw ingestion consent?",
    effects: [
      <>
        Your pulse answers are deleted, and your login and name are removed from
        stored activity. Some copies can remain for a while; the{" "}
        <Link href="/privacy" className="underline">
          Privacy page
        </Link>{" "}
        says which.
      </>,
      "Your other consents are withdrawn too, and your workspace membership is deactivated.",
      "Granting ingestion again does not bring back deleted data or reactivate your membership.",
    ],
  },
  pulse: {
    question: "Withdraw pulse survey consent?",
    effects: [
      "Your past pulse answers are deleted right away.",
      "Team results are recalculated and may be hidden.",
      "Granting pulse consent again does not bring the answers back.",
    ],
  },
};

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
      className="mt-3 ml-7 rounded border border-[var(--border)] p-3 text-sm"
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
        <button
          type="button"
          onClick={onConfirm}
          className="rounded border border-[var(--border)] px-3 py-1 font-semibold"
        >
          Confirm withdrawal
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded border border-[var(--border)] px-3 py-1"
        >
          Cancel
        </button>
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
  const [notice, setNotice] = useState<string | null>(null);
  const [busyScope, setBusyScope] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const [confirming, setConfirming] = useState<string | null>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const toggleRefs = useRef<Record<string, HTMLInputElement | null>>({});
  const readOnly = role === "viewer";

  useEffect(() => {
    let active = true;
    apiGet<ConsentsPayload>(`/api/v1/tenants/${slug}/me/consents`)
      .then((payload) => {
        if (!active) return;
        setScopes(payload.scopes);
        setError(null);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setError(
          reason instanceof ApiError
            ? reason.message
            : "Could not load consents.",
        );
      });
    return () => {
      active = false;
    };
  }, [slug, nonce]);

  function reload(): void {
    setNonce((value) => value + 1);
  }

  async function grant(scope: string): Promise<void> {
    setBusyScope(scope);
    setNotice(null);
    try {
      await apiPost<ConsentScopeState>(`/api/v1/tenants/${slug}/me/consents`, {
        scope,
      });
      setNotice(
        "Consent granted. You can withdraw it at any time; every change is audited.",
      );
      reload();
    } catch (reason) {
      setError(
        reason instanceof ApiError
          ? reason.message
          : "Could not grant consent.",
      );
    } finally {
      setBusyScope(null);
    }
  }

  async function withdraw(scope: string): Promise<void> {
    setBusyScope(scope);
    setNotice(null);
    try {
      await apiPost<Record<string, unknown>>(
        `/api/v1/tenants/${slug}/me/consents/${scope}/withdraw`,
      );
      setNotice(
        SCOPE_INFO[scope]?.withdrawal ??
          "Consent withdrawn. Changes complete within 24 hours.",
      );
      reload();
    } catch (reason) {
      setError(
        reason instanceof ApiError
          ? reason.message
          : "Could not withdraw consent.",
      );
    } finally {
      setBusyScope(null);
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

  if (error && scopes === null) {
    return (
      <Panel>
        <p>{error}</p>
        <button
          type="button"
          onClick={reload}
          className="mt-4 rounded border border-[var(--border)] px-4 py-2"
        >
          Retry
        </button>
      </Panel>
    );
  }
  if (scopes === null) return <p role="status">Loading consents…</p>;

  return (
    <div className="space-y-6">
      {error ? (
        <Panel>
          <p role="alert">{error}</p>
        </Panel>
      ) : null}
      {notice ? (
        <Panel>
          <p role="status">{notice}</p>
        </Panel>
      ) : null}
      <Panel>
        <h2 className="text-xl font-semibold">My consent scopes</h2>
        <p className="muted mt-2 text-sm">
          Nothing is consented by default. Withdrawal is immediate for the
          contribution map and pulse responses; the ingestion purge completes
          within 24 hours at most.
        </p>
        <ul className="mt-5 space-y-5">
          {scopes.map((state) => {
            const info = SCOPE_INFO[state.scope];
            const busy = busyScope === state.scope;
            return (
              <li
                key={state.scope}
                className="border-t border-[var(--border)] pt-4 first:border-t-0 first:pt-0"
              >
                <label className="flex items-start gap-3">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={state.granted}
                    disabled={readOnly || busy}
                    aria-label={info?.title ?? state.scope}
                    ref={(node) => {
                      toggleRefs.current[state.scope] = node;
                    }}
                    onChange={(event) => {
                      if (event.target.checked) void grant(state.scope);
                      else askOrWithdraw(state.scope, event.target);
                    }}
                  />
                  <span>
                    <span className="block font-semibold">
                      {info?.title ?? state.scope}
                    </span>
                    <span className="muted mt-1 block text-sm">
                      {info?.description}
                    </span>
                  </span>
                </label>
                <div className="mt-3 flex flex-wrap items-center gap-3 pl-7">
                  <span className="muted text-xs" data-testid="consent-state">
                    {state.granted
                      ? `Granted${state.granted_at ? ` at ${state.granted_at}` : ""}`
                      : state.withdrawn_at
                        ? `Withdrawn at ${state.withdrawn_at}`
                        : "Not granted"}
                  </span>
                  {state.granted ? (
                    <button
                      type="button"
                      disabled={readOnly || busy}
                      onClick={(event) =>
                        askOrWithdraw(state.scope, event.currentTarget)
                      }
                      className="rounded border border-[var(--border)] px-3 py-1 text-sm"
                    >
                      Withdraw {state.scope}
                    </button>
                  ) : null}
                </div>
                {confirming === state.scope ? (
                  <ConfirmWithdrawal
                    scope={state.scope}
                    onConfirm={() => {
                      setConfirming(null);
                      toggleRefs.current[state.scope]?.focus();
                      void withdraw(state.scope);
                    }}
                    onCancel={() => {
                      setConfirming(null);
                      openerRef.current?.focus();
                    }}
                  />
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
