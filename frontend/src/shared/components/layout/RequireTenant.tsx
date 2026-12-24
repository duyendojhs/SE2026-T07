"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { apiOrigin } from "@/shared/api/http";
import { useMe } from "@/shared/api/session";
import type { MePayload } from "@/shared/api/types";
import { DemoLoginButton } from "@/shared/components/layout/DemoLoginButton";
import { Panel } from "@/shared/components/ui/Panel";

export interface TenantContext {
  slug: string;
  me: MePayload;
}

export function RequireTenant({
  children,
}: {
  children: (context: TenantContext) => ReactNode;
}): React.JSX.Element {
  const { state, reload } = useMe();
  // A retry keeps the error panel, so that its button keeps keyboard focus.
  const [retried, setRetried] = useState(false);
  const retrying = retried && state.status === "loading";
  const headingRef = useRef<HTMLHeadingElement>(null);

  // After a retry that did not fail again, the button is gone.
  useEffect(() => {
    if (!retried || state.status === "loading" || state.status === "error") {
      return;
    }
    if (document.activeElement !== document.body) return;
    (headingRef.current ?? document.getElementById("main-content"))?.focus();
  }, [retried, state.status]);

  if (state.status === "loading" && !retrying) {
    return (
      <Panel>
        <p role="status">Loading workspace…</p>
      </Panel>
    );
  }
  if (state.status === "unauthorized") {
    return (
      <Panel>
        <h2 ref={headingRef} tabIndex={-1} className="text-xl font-semibold">
          Sign in required
        </h2>
        <p className="muted mt-3">
          Sign in with GitHub to open your team workspace.
        </p>
        <a
          className="mt-5 inline-block rounded bg-[var(--primary)] px-4 py-2 font-semibold text-white"
          href={`${apiOrigin()}/api/v1/auth/github/login`}
        >
          Sign in with GitHub
        </a>
        <DemoLoginButton onSuccess={reload} />
      </Panel>
    );
  }
  if (state.status === "not-authorized") {
    return (
      <Panel>
        <h2 ref={headingRef} tabIndex={-1} className="text-xl font-semibold">
          No workspace authorized
        </h2>
        <p className="muted mt-3">
          Your GitHub account is signed in, but no team workspace is linked to
          it yet. Install the GitHub App on your repository to continue.
        </p>
        <a
          className="mt-5 inline-block rounded bg-[var(--primary)] px-4 py-2 font-semibold text-white"
          href={`${apiOrigin()}/api/v1/auth/github/install`}
        >
          Install the GitHub App
        </a>
      </Panel>
    );
  }
  if (state.status === "error" || state.status === "loading") {
    return (
      <Panel>
        {/* A new element for each failure, so that it is announced again. */}
        <div
          key={retrying ? "retrying" : "failed"}
          role={retrying ? "status" : "alert"}
        >
          <h2 className="text-xl font-semibold">Workspace unavailable</h2>
          <p className="muted mt-3">
            {state.status === "error" ? state.message : "Retrying…"}
          </p>
        </div>
        <button
          type="button"
          aria-disabled={retrying || undefined}
          onClick={() => {
            if (retrying) return;
            setRetried(true);
            reload();
          }}
          className="mt-5 rounded border border-[var(--border)] px-4 py-2 aria-disabled:opacity-50"
        >
          Retry
        </button>
      </Panel>
    );
  }
  return (
    <>
      {state.me.demo_mode ? (
        <div
          role="status"
          className="mb-6 rounded border border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-sm font-medium"
        >
          Demo Workspace · Synthetic Data · Consent Pre-Seeded
        </div>
      ) : null}
      {children({ slug: state.me.tenant_slug, me: state.me })}
    </>
  );
}
