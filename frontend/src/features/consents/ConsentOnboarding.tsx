"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { apiPost, ApiError } from "@/shared/api/http";
import { useMe } from "@/shared/api/session";
import type { ConsentsPayload } from "@/shared/api/types";
import { useApi } from "@/shared/api/useApi";
import { Button } from "@/shared/components/ui/Button";
import { Panel } from "@/shared/components/ui/Panel";
import { consentName } from "@/shared/lib/labels";
import { SCOPE_INFO } from "./scopes";

const SCOPES = Object.keys(SCOPE_INFO);

// "Continue without granting" lasts for the visit. It is kept in memory only:
// the storage texts promise that nothing else is stored.
const dismissed = new Set<string>();

/** True only for a person who has never granted or withdrawn anything. */
function neverChose(payload: ConsentsPayload | null): boolean {
  return (
    payload !== null &&
    SCOPES.every((scope) =>
      payload.scopes.some(
        (state) =>
          state.scope === scope &&
          !state.granted &&
          !state.granted_at &&
          !state.withdrawn_at,
      ),
    )
  );
}

const names = (scopes: string[]): string => scopes.map(consentName).join(", ");

/** Only a 4xx answer is certain to have recorded nothing. */
const refused = (reason: unknown): boolean =>
  reason instanceof ApiError && reason.status >= 400 && reason.status < 500;

/** What may have been recorded, and where to look. */
function Unconfirmed({ scopes }: { scopes: string[] }): React.JSX.Element {
  return (
    <>
      Could not confirm: {names(scopes)}. Check on{" "}
      <Link href="/settings/consents" className="underline">
        the Consents page
      </Link>
      . Saving again is safe.
    </>
  );
}

/**
 * The first choice of consents, above the Overview. It is not a dialog: it
 * covers nothing, takes no focus, and the page works without an answer.
 */
export function ConsentOnboarding({
  onSaved,
}: {
  /** Something was granted: figures that depend on it are out of date. */
  onSaved: () => void;
}): React.JSX.Element | null {
  const { state } = useMe();
  const me = state.status === "ready" ? state.me : null;
  // Viewers cannot grant, and the demo arrives with its choices made.
  if (!me || me.demo_mode || (me.role !== "owner" && me.role !== "member")) {
    return null;
  }
  const person = `${me.tenant_slug}:${me.github_id}`;
  return (
    <FirstChoice
      key={person}
      person={person}
      slug={me.tenant_slug}
      onSaved={onSaved}
    />
  );
}

function FirstChoice({
  person,
  slug,
  onSaved,
}: {
  person: string;
  slug: string;
  onSaved: () => void;
}): React.JSX.Element | null {
  const path = `/api/v1/tenants/${slug}/me/consents`;
  const [hidden, setHidden] = useState(() => dismissed.has(person));
  const { data } = useApi<ConsentsPayload>(hidden ? null : path);
  const [ticked, setTicked] = useState<string[]>([]);
  const [saved, setSaved] = useState<string[]>([]);
  const [failed, setFailed] = useState<string[]>([]);
  // Kept until a save succeeds: a later refusal does not undo a lost answer.
  const [unknown, setUnknown] = useState<string[]>([]);
  const [hint, setHint] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const running = useRef(false);
  const confirmation = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (done) confirmation.current?.focus();
  }, [done]);

  function finish(): void {
    setDone(true);
    onSaved();
  }

  async function save(): Promise<void> {
    if (running.current) return;
    const wanted = SCOPES.filter(
      (scope) => ticked.includes(scope) && !saved.includes(scope),
    );
    if (wanted.length === 0) {
      setHint(true);
      return;
    }
    running.current = true;
    setBusy(true);
    setHint(false);
    setFailed([]);
    const no: string[] = [];
    const lost: string[] = [];
    // One at a time: each grant is its own entry in the audit log.
    for (const scope of wanted) {
      try {
        await apiPost(path, { scope });
        setSaved((all) => [...all, scope]);
        setUnknown((all) => all.filter((other) => other !== scope));
      } catch (reason) {
        if (refused(reason)) no.push(scope);
        else lost.push(scope);
      }
    }
    running.current = false;
    setBusy(false);
    setUnknown((all) => [...new Set([...all, ...lost])]);
    if (no.length + lost.length === 0) finish();
    else setFailed(no);
  }

  function carryOn(): void {
    if (running.current) return;
    dismissed.add(person);
    // What was saved, or may have been, is still said.
    if (saved.length + unknown.length > 0) {
      finish();
      return;
    }
    setHidden(true);
    const heading = document.querySelector<HTMLElement>("main h1");
    heading?.setAttribute("tabindex", "-1");
    heading?.focus();
  }

  if (done) {
    return (
      <div
        ref={confirmation}
        tabIndex={-1}
        className="mb-6 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-4 py-3 text-sm"
      >
        {saved.length > 0 ? (
          <p>
            Your choices are saved: {names(saved)}. Change them at any time on{" "}
            <Link href="/settings/consents" className="underline">
              the Consents page
            </Link>
            .
          </p>
        ) : null}
        {unknown.length > 0 ? (
          <p>
            <Unconfirmed scopes={unknown} />
          </p>
        ) : null}
      </div>
    );
  }
  if (hidden || !neverChose(data)) return null;
  const notSaved = failed.filter((scope) => !unknown.includes(scope));

  return (
    <section aria-labelledby="first-choice" className="mb-6">
      <Panel>
        <h2 id="first-choice" className="text-base font-semibold">
          Choose what you share
        </h2>
        <p className="muted mt-1 text-sm">
          Nothing is granted yet, and the team pages work either way.
        </p>
        <ul className="mt-4 grid gap-3 lg:grid-cols-2">
          {SCOPES.map((scope) => {
            const info = SCOPE_INFO[scope]!;
            const kept = saved.includes(scope);
            return (
              <li
                key={scope}
                className="flex items-start justify-between gap-3 rounded-lg border border-[var(--border)] p-3 text-sm"
              >
                <div className="min-w-0">
                  <label
                    htmlFor={`first-${scope}`}
                    className="block cursor-pointer font-semibold"
                  >
                    {consentName(scope)}
                  </label>
                  <div id={`first-${scope}-about`} className="muted">
                    <p className="mt-1">{info.description}</p>
                    {scope === "ingestion" ? (
                      <p className="mt-1">
                        With this, your name can appear on your own activity
                        from the next sync on.
                      </p>
                    ) : null}
                    <p className="mt-1">If you withdraw: {info.onWithdraw}</p>
                  </div>
                </div>
                <input
                  id={`first-${scope}`}
                  type="checkbox"
                  aria-describedby={`first-${scope}-about`}
                  className="h-6 w-6 shrink-0 accent-[var(--primary)]"
                  checked={kept || ticked.includes(scope)}
                  disabled={kept}
                  aria-disabled={busy || undefined}
                  onChange={(event) => {
                    if (running.current) return;
                    const on = event.target.checked;
                    setHint(false);
                    setTicked((all) =>
                      on
                        ? [...all, scope]
                        : all.filter((other) => other !== scope),
                    );
                  }}
                />
              </li>
            );
          })}
        </ul>
        {failed.length + unknown.length > 0 && !busy ? (
          <p role="alert" className="mt-3 text-sm text-[var(--danger-text)]">
            {saved.length > 0 ? `Saved: ${names(saved)}. ` : ""}
            {notSaved.length > 0 ? `Not saved: ${names(notSaved)}. ` : ""}
            {unknown.length > 0 ? <Unconfirmed scopes={unknown} /> : null}
            {unknown.length === 0 ? "Save again to retry." : null}
          </p>
        ) : null}
        <p role="status" className="text-sm">
          {hint
            ? "Tick at least one box to save, or continue without granting."
            : busy
              ? "Saving…"
              : ""}
        </p>
        {/* Three buttons of one kind: none is pushed. */}
        <div className="mt-3 flex flex-wrap gap-3">
          <Button
            type="button"
            aria-disabled={busy || undefined}
            onClick={() => void save()}
          >
            Save choices
          </Button>
          <Button
            type="button"
            aria-disabled={busy || undefined}
            onClick={() => {
              if (running.current) return;
              setHint(false);
              setTicked(SCOPES);
            }}
          >
            Select all
          </Button>
          <Button
            type="button"
            aria-disabled={busy || undefined}
            onClick={carryOn}
          >
            Continue without granting
          </Button>
        </div>
      </Panel>
    </section>
  );
}
