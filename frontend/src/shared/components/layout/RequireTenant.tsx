"use client";

import type { ReactNode } from "react";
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

  if (state.status === "loading") {
    return (
      <Panel>
        <p role="status">Loading workspace…</p>
      </Panel>
    );
  }
  if (state.status === "unauthorized") {
    return (
      <Panel>
        <h2 className="text-xl font-semibold">Sign in required</h2>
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
        <h2 className="text-xl font-semibold">No workspace authorized</h2>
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
  if (state.status === "error") {
    return (
      <Panel>
        <h2 className="text-xl font-semibold">Workspace unavailable</h2>
        <p className="muted mt-3">{state.message}</p>
        <button
          type="button"
          onClick={reload}
          className="mt-5 rounded border border-[var(--border)] px-4 py-2"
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
