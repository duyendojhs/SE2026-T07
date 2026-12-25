"use client";

import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { ChevronDown } from "lucide-react";
import { apiGet, ApiError, apiUrl } from "@/shared/api/http";
import { useMe } from "@/shared/api/session";
import { Button } from "@/shared/components/ui/Button";

/** True only when /me confirms that the session is gone. */
async function endSession(): Promise<boolean> {
  // The answer is a redirect. Following it would repeat the POST to the
  // frontend, so it is left alone and /me tells whether the cookie is gone.
  try {
    await fetch(apiUrl("/api/v1/auth/logout"), {
      method: "POST",
      credentials: "include",
      redirect: "manual",
    });
  } catch {
    // The cookie may be gone although the answer was lost.
  }
  try {
    await apiGet("/api/v1/me");
    return false;
  } catch (reason: unknown) {
    return reason instanceof ApiError && reason.status === 401;
  }
}

export interface SignOut {
  signingOut: boolean;
  failed: boolean;
  signOut: () => Promise<void>;
}

/** Held by the frame, so that a new page does not lose a running sign-out. */
export const SignOutContext = createContext<SignOut | null>(null);

export function useSignOutState(): SignOut {
  const [signingOut, setSigningOut] = useState(false);
  const [failed, setFailed] = useState(false);
  const inFlightRef = useRef(false);

  async function signOut(): Promise<void> {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setSigningOut(true);
    setFailed(false);
    if (await endSession()) {
      // A new document, so that nothing of the old session stays in memory.
      window.location.replace("/login");
      return;
    }
    inFlightRef.current = false;
    setSigningOut(false);
    setFailed(true);
  }

  return { signingOut, failed, signOut };
}

/**
 * The signed-in account: a button that opens the role and "Sign out".
 * Nothing while the account is unknown or signed out.
 */
export function Account(): React.JSX.Element | null {
  const { state } = useMe();
  const shared = useContext(SignOutContext);
  const own = useSignOutState();
  const { signingOut, failed, signOut } = shared ?? own;
  // A failure must be seen, also after the panel or the page was left.
  const [open, setOpen] = useState(failed);
  const [seenFailed, setSeenFailed] = useState(failed);
  if (failed !== seenFailed) {
    setSeenFailed(failed);
    if (failed) setOpen(true);
  }
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return;
    const root = rootRef.current;
    const close = (): void => {
      const focused = document.activeElement;
      setOpen(false);
      // Focus the person moved elsewhere stays there.
      if (!focused || focused === document.body || root?.contains(focused)) {
        triggerRef.current?.focus();
      }
    };
    // As in the dialog: a drag that leaves the panel is not a press outside.
    let pressedOutside = false;
    const press = (event: Event): void => {
      pressedOutside = !root?.contains(event.target as Node);
    };
    const click = (event: Event): void => {
      if (pressedOutside && !root?.contains(event.target as Node)) close();
      pressedOutside = false;
    };
    const key = (event: KeyboardEvent): void => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("pointerdown", press, true);
    document.addEventListener("click", click, true);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", press, true);
      document.removeEventListener("click", click, true);
      document.removeEventListener("keydown", key);
    };
  }, [open]);

  if (state.status !== "ready" && state.status !== "not-authorized")
    return null;
  const { login, role } = state.me;

  return (
    <div
      ref={rootRef}
      className="relative min-w-0 text-sm font-normal"
      // Tabbing out closes the panel and leaves the focus where it went.
      onBlur={(event) => {
        const next = event.relatedTarget;
        if (next && !event.currentTarget.contains(next)) setOpen(false);
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
        className="flex min-h-10 w-full max-w-40 items-center gap-1.5 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] px-3 font-semibold hover:bg-[var(--surface-subtle)] lg:min-h-8 lg:max-w-56"
      >
        <span className="sr-only">Signed in as </span>
        <span className="truncate">{login}</span>
        <ChevronDown aria-hidden="true" size={14} className="shrink-0" />
      </button>
      <div
        id={panelId}
        hidden={!open}
        className="surface shell-border absolute right-0 top-full z-30 mt-1 w-60 max-w-[calc(100vw-2rem)] rounded-xl border p-3 text-left shadow-lg"
      >
        <p className="font-semibold [overflow-wrap:anywhere]">{login}</p>
        <p className="muted">{role}</p>
        <Button
          type="button"
          aria-disabled={signingOut || undefined}
          onClick={() => void signOut()}
          className="mt-3 w-full"
        >
          {signingOut ? "Signing out…" : "Sign out"}
        </Button>
        {failed ? (
          <p role="alert" className="mt-2">
            Could not sign out. You may still be signed in.
          </p>
        ) : null}
      </div>
    </div>
  );
}
