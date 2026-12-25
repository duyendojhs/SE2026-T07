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
    "bg-[var(--success)]",
  ],
  [
    "Your choice.",
    "Four permissions, all off until you grant them.",
    "bg-[var(--primary)]",
  ],
  [
    "Team insights.",
    "Individuals are never ranked or scored.",
    "bg-[var(--warning)]",
  ],
] as const;

// The GitHub mark (Octicons, MIT). Inline, so that nothing is loaded.
function GitHubMark(): React.JSX.Element {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      className="size-4 shrink-0 fill-current"
    >
      <path d="M8 0c4.42 0 8 3.58 8 8a8.013 8.013 0 0 1-5.45 7.59c-.4.08-.55-.17-.55-.38 0-.27.01-1.13.01-2.2 0-.75-.25-1.23-.54-1.48 1.78-.2 3.65-.88 3.65-3.95 0-.88-.31-1.59-.82-2.15.08-.2.36-1.02-.08-2.12 0 0-.67-.22-2.2.82-.64-.18-1.32-.27-2-.27-.68 0-1.36.09-2 .27-1.53-1.03-2.2-.82-2.2-.82-.44 1.1-.16 1.92-.08 2.12-.51.56-.82 1.28-.82 2.15 0 3.06 1.86 3.75 3.64 3.95-.23.2-.44.55-.51 1.07-.46.21-1.61.55-2.33-.66-.15-.24-.6-.83-1.23-.82-.67.01-.27.38.01.53.34.19.73.9.82 1.13.16.45.68 1.31 2.69.94 0 .67.01 1.3.01 1.49 0 .21-.15.45-.55.38A7.995 7.995 0 0 1 0 8c0-4.42 3.58-8 8-8Z" />
    </svg>
  );
}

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
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:border focus:border-[var(--control-border)] focus:bg-[var(--surface)] focus:px-3 focus:py-2 focus:shadow-lg"
      >
        Skip to content
      </a>
      <main
        id="main-content"
        tabIndex={-1}
        className="flex min-h-dvh items-center justify-center p-4 focus-visible:outline-offset-[-4px] sm:p-6"
      >
        <div className="surface grid w-full max-w-5xl overflow-hidden rounded-2xl border border-[var(--border)] lg:min-h-[42.5rem] lg:grid-cols-2">
          {/* First in the page, so that a phone shows signing in at once. */}
          <div className="flex flex-col justify-center p-6 sm:p-8 lg:order-last">
            <h1 className="text-2xl font-bold">Sign in</h1>
            <p className="muted mt-2 text-sm">
              Sign in with GitHub to open your team workspace. Only repository
              metadata is read.
            </p>
            <ButtonLink className="mt-5 justify-center" href={loginUrl}>
              <GitHubMark />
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
          <div className="flex flex-col border-t border-[var(--border)] bg-[var(--primary-soft)] p-6 sm:p-8 lg:border-r lg:border-t-0">
            <div className="flex items-center gap-3">
              <span
                aria-hidden="true"
                className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-[var(--primary)] text-xs font-bold text-white"
              >
                PC
              </span>
              <p className="leading-tight">
                <span className="block text-sm font-bold">Project Coach</span>
                <span className="muted block text-xs">
                  Metadata-only collaboration insights
                </span>
              </p>
            </div>
            <h2 className="mt-8 text-2xl font-bold leading-tight sm:text-[1.75rem]">
              Calm, evidence-first visibility for student teams.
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
            <ul className="mt-6 space-y-2 text-sm lg:mt-auto lg:pt-6">
              {PROMISES.map(([title, text, dot]) => (
                <li key={title} className="flex gap-2">
                  <span
                    aria-hidden="true"
                    className={`mt-1.5 size-2 shrink-0 rounded-full ${dot}`}
                  />
                  <span>
                    <strong>{title}</strong> {text}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </main>
    </SidebarCollapsedContext.Provider>
  );
}
