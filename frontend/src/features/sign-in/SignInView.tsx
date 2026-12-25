"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";
import {
  CookieSettingsButton,
  SidebarCollapsedContext,
} from "@/shared/components/layout/CookieSettings";
import { DemoLoginButton } from "@/shared/components/layout/DemoLoginButton";
import { readPreference } from "@/shared/components/layout/sidebarPreference";
import { Badge } from "@/shared/components/ui/Badge";
import { ButtonLink } from "@/shared/components/ui/Button";

const never = (): (() => void) => () => {};
const storedCollapsed = (): boolean => readPreference().value === "collapsed";
const link =
  "inline-flex min-h-10 items-center text-[var(--primary)] underline underline-offset-2 sm:min-h-6";

// What the product does today, from the build contract.
const PROMISES = [
  [
    "Code stays private.",
    "Source code, patches, diffs and comment bodies are never stored.",
  ],
  ["Your choice.", "Four permissions, all off until you grant them."],
  ["Team insights.", "Individuals are never ranked or scored."],
] as const;

// Made-up figures: they show the kind of thing a workspace reports.
const EXAMPLE = [
  ["Median time to merge", "26 h"],
  ["Median first review", "5 h"],
  ["Open pull requests", "3"],
] as const;

export function SignInView({
  loginUrl,
}: {
  loginUrl: string;
}): React.JSX.Element {
  // There is no sidebar here, so the cookie dialog must be told its state:
  // saving must not open a sidebar that was stored as collapsed.
  const collapsed = useSyncExternalStore(never, storedCollapsed, () => false);
  return (
    <SidebarCollapsedContext.Provider value={collapsed}>
      <a
        href="#main-content"
        className="surface sr-only z-50 rounded p-3 focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to content
      </a>
      <main
        id="main-content"
        tabIndex={-1}
        className="flex min-h-dvh items-center justify-center p-4 focus-visible:outline-offset-[-4px] sm:p-6"
      >
        <div className="surface grid w-full max-w-5xl overflow-hidden rounded-2xl border border-[var(--border)] lg:grid-cols-2">
          {/* First in the page, so that a phone shows signing in at once. */}
          <div className="flex flex-col justify-center p-6 sm:p-8 lg:order-last">
            <h1 className="text-2xl font-bold">Sign in</h1>
            <p className="muted mt-2 text-sm">
              Sign in with GitHub to open your team workspace. Only repository
              metadata is read.
            </p>
            <ButtonLink className="mt-5 justify-center" href={loginUrl}>
              Sign in with GitHub
            </ButtonLink>
            <div className="[&_button]:w-full">
              <DemoLoginButton />
            </div>
            <p className="muted mt-3 text-xs">
              Sign-in uses the GitHub App; no personal access token is stored.
            </p>
            <div className="mt-5 rounded-xl border border-[var(--border)] bg-[var(--background)] p-4 text-sm">
              <h2 className="font-semibold">Your privacy</h2>
              <p className="muted mt-1">
                We only use cookies needed to sign you in.
              </p>
              {/* Not a paragraph: the dialog is drawn inside. */}
              <div className="mt-1 flex flex-wrap gap-x-4">
                <Link href="/privacy" className={link}>
                  Read the privacy policy
                </Link>
                <CookieSettingsButton className={link}>
                  Cookie details
                </CookieSettingsButton>
              </div>
            </div>
          </div>
          <div className="border-t border-[var(--border)] bg-[var(--primary-soft)] p-6 sm:p-8 lg:border-r lg:border-t-0">
            <p className="font-semibold">GitHub Project Coach</p>
            <h2 className="mt-4 text-xl font-bold">
              Review flow, progress and collaboration risks for student teams.
            </h2>
            <p className="mt-2 text-sm">
              It reads metadata from the repositories your team authorizes and
              turns it into explainable team findings, progress views and cited
              weekly summaries.
            </p>
            <div
              role="group"
              aria-label="Example figures, not real data"
              className="surface mt-5 rounded-xl border border-[var(--border)] p-3 text-sm"
            >
              <Badge tone="neutral">Example only</Badge>
              <dl className="mt-3 grid grid-cols-1 gap-2 min-[360px]:grid-cols-3">
                {EXAMPLE.map(([label, value]) => (
                  <div
                    key={label}
                    className="flex flex-col rounded-lg border border-[var(--border)] p-2 text-center"
                  >
                    <dt className="muted text-xs">{label}</dt>
                    <dd className="mt-auto text-base font-bold tabular-nums">
                      {value}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
            <ul className="mt-5 space-y-2 text-sm">
              {PROMISES.map(([title, text]) => (
                <li key={title}>
                  <strong>{title}</strong> {text}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </main>
    </SidebarCollapsedContext.Provider>
  );
}
