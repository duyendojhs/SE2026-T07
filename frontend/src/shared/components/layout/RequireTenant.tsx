"use client";

import {
  FolderGit2,
  Loader,
  LogIn,
  TriangleAlert,
  type LucideProps,
} from "lucide-react";
import { forwardRef, useEffect, useRef, useState, type ReactNode } from "react";
import { apiOrigin } from "@/shared/api/http";
import { useMe } from "@/shared/api/session";
import type { MePayload } from "@/shared/api/types";
import { DemoLoginButton } from "@/shared/components/layout/DemoLoginButton";
import { Notice } from "@/shared/components/ui/Notice";
import { StatePanel } from "@/shared/components/ui/StatePanel";
import { Button, ButtonLink } from "@/shared/components/ui/Button";

/** Still with reduced motion; the text beside it says what is happening. */
const SpinningLoader = forwardRef<SVGSVGElement, LucideProps>(
  function SpinningLoader({ className = "", ...props }, ref) {
    return (
      <Loader
        ref={ref}
        {...props}
        className={`${className} motion-safe:animate-spin`}
      />
    );
  },
);

export interface TenantContext {
  slug: string;
  me: MePayload;
}

export function RequireTenant({
  children,
  header,
}: {
  children: (context: TenantContext) => ReactNode;
  /** For a page that draws its own header once the workspace is there. */
  header?: ReactNode;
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
      <>
        {header}
        <StatePanel icon={SpinningLoader}>
          <p role="status">Loading workspace…</p>
        </StatePanel>
      </>
    );
  }
  if (state.status === "unauthorized") {
    return (
      <>
        {header}
        <StatePanel icon={LogIn}>
          <h2
            ref={headingRef}
            tabIndex={-1}
            className="text-base font-semibold"
          >
            Sign in required
          </h2>
          <p className="muted mt-3">
            You are signed out, or your session has ended. Sign in with GitHub
            to open your team workspace.
          </p>
          <ButtonLink
            className="mt-5"
            href={`${apiOrigin()}/api/v1/auth/github/login`}
          >
            Sign in with GitHub
          </ButtonLink>
          <DemoLoginButton onSuccess={reload} />
        </StatePanel>
      </>
    );
  }
  if (state.status === "not-authorized") {
    return (
      <>
        {header}
        <StatePanel icon={FolderGit2}>
          <h2
            ref={headingRef}
            tabIndex={-1}
            className="text-base font-semibold"
          >
            No workspace authorized
          </h2>
          <p className="muted mt-3">
            Your GitHub account is signed in, but no team workspace is linked to
            it yet. Install the GitHub App on your repository to continue.
          </p>
          <ButtonLink
            className="mt-5"
            href={`${apiOrigin()}/api/v1/auth/github/install`}
          >
            Install the GitHub App
          </ButtonLink>
        </StatePanel>
      </>
    );
  }
  if (state.status === "error" || state.status === "loading") {
    return (
      <>
        {header}
        <StatePanel icon={TriangleAlert}>
          {/* A new element for each failure, so that it is announced again. */}
          <div
            key={retrying ? "retrying" : "failed"}
            role={retrying ? "status" : "alert"}
          >
            <h2 className="text-base font-semibold">Workspace unavailable</h2>
            <p className="muted mt-3">
              {state.status === "error" ? state.message : "Retrying…"}
            </p>
          </div>
          <Button
            type="button"
            variant="primary"
            aria-disabled={retrying || undefined}
            onClick={() => {
              if (retrying) return;
              setRetried(true);
              reload();
            }}
            className="mt-5"
          >
            Retry
          </Button>
        </StatePanel>
      </>
    );
  }
  return (
    <>
      {state.me.demo_mode ? (
        <Notice role="status" className="mb-6 !py-2 font-medium">
          Demo Workspace · Synthetic Data · Consent Pre-Seeded
        </Notice>
      ) : null}
      {children({ slug: state.me.tenant_slug, me: state.me })}
    </>
  );
}
