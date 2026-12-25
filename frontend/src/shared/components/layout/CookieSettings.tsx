"use client";

import Link from "next/link";
import { createContext, useContext, useState } from "react";
import { Button } from "@/shared/components/ui/Button";
import { Dialog } from "@/shared/components/ui/Dialog";
import {
  forgetPreference,
  readPreference,
  savePreference,
} from "./sidebarPreference";

/** What the sidebar shows now, so that "Allow" can store it at once. */
export const SidebarCollapsedContext = createContext(false);

function Row({
  title,
  side,
  children,
}: {
  title: string;
  side: React.ReactNode;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <li className="shell-border flex items-start justify-between gap-3 rounded-xl border bg-[var(--background)] p-3">
      <div className="min-w-0">
        <h3 className="font-semibold">{title}</h3>
        <p className="muted mt-0.5">{children}</p>
      </div>
      <div className="shrink-0">{side}</div>
    </li>
  );
}

function Settings({ onClose }: { onClose: () => void }): React.JSX.Element {
  const collapsed = useContext(SidebarCollapsedContext);
  // Read when the dialog opens: another tab may have changed it.
  const [preference] = useState(readPreference);
  const [allowed, setAllowed] = useState(preference.value !== null);
  const [refused, setRefused] = useState(!preference.available);

  function save(): void {
    const done = allowed ? savePreference(collapsed) : forgetPreference();
    if (done) onClose();
    else setRefused(true);
  }

  return (
    <div className="text-sm">
      <p className="muted">We only use cookies needed to sign you in.</p>
      <ul className="mt-3 space-y-2.5">
        <Row
          title="Sign-in cookies"
          side={
            <span className="rounded-full bg-[var(--success-soft)] px-2 py-0.5 text-xs font-semibold text-[var(--success-text)]">
              Always active
            </span>
          }
        >
          One keeps you signed in for up to a day, or until you sign out.
          Another protects the GitHub sign-in while it runs and lasts at most 10
          minutes.
        </Row>
        <Row
          title="Sidebar preference"
          side={
            <label className="inline-flex min-h-6 cursor-pointer items-center gap-1.5 font-medium">
              <input
                type="checkbox"
                className="size-4 accent-[var(--primary)]"
                checked={allowed}
                disabled={!preference.available}
                onChange={(event) => setAllowed(event.target.checked)}
              />
              Allow
            </label>
          }
        >
          Remembers whether the sidebar is collapsed. It is not a cookie: it
          stays in this browser and is never sent to us.
        </Row>
        <Row
          title="Analytics & advertising cookies"
          side={
            <span className="shell-border muted rounded-full border px-2 py-0.5 text-xs">
              Not used
            </span>
          }
        >
          We don’t use cookies to track your activity or show ads.
        </Row>
      </ul>
      {refused ? (
        <p role="alert" className="mt-3 text-[var(--warning-text)]">
          This browser does not allow saving this preference.
        </p>
      ) : null}
      <div className="shell-border mt-4 flex flex-wrap items-center justify-between gap-3 border-t pt-4">
        <Link
          href="/settings/consents"
          onClick={onClose}
          className="inline-flex min-h-6 items-center text-[var(--primary)] underline"
        >
          Manage permissions →
        </Link>
        <div className="flex flex-wrap gap-2">
          <Link
            href="/privacy"
            onClick={onClose}
            className="inline-flex min-h-10 items-center rounded-lg border border-[var(--control-border)] px-3 font-semibold hover:bg-[var(--surface-subtle)] sm:min-h-9"
          >
            Full Privacy Policy
          </Link>
          <Button type="button" variant="primary" onClick={save}>
            Save
          </Button>
        </div>
      </div>
    </div>
  );
}

/** Opens the dialog. For the footer, the sign-in page and the Privacy page. */
export function CookieSettingsButton({
  className,
  children = "Privacy & Cookies",
}: {
  className?: string;
  children?: React.ReactNode;
}): React.JSX.Element {
  const [open, setOpen] = useState(false);
  const close = (): void => setOpen(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className={className}>
        {children}
      </button>
      <Dialog open={open} onClose={close} title="Privacy & Cookie Settings">
        <Settings onClose={close} />
      </Dialog>
    </>
  );
}
