"use client";

import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { usePathname } from "next/navigation";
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
 * The signed-in person's GitHub picture, with their first letter until it has
 * loaded and whenever it cannot be had. The browser asks GitHub for it.
 */
function Avatar({
  githubId,
  login,
  small,
}: {
  /** Undefined: ask for nothing. */
  githubId: number | undefined;
  login: string;
  small: boolean;
}): React.JSX.Element {
  const [shown, setShown] = useState<"loading" | "loaded" | "failed">(
    "loading",
  );
  const known = Number.isSafeInteger(githubId) && githubId! > 0;
  const size = small ? 18 : 20;
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size }}
      className="relative flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-[var(--primary-soft)] text-xs font-bold text-[var(--primary)]"
    >
      {shown === "loaded" ? null : login.charAt(0).toUpperCase()}
      {known && shown !== "failed" ? (
        // A plain img: the image optimizer would fetch it through our server.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={`https://avatars.githubusercontent.com/u/${githubId}?s=64&v=4`}
          alt=""
          width={size}
          height={size}
          referrerPolicy="no-referrer"
          onLoad={() => setShown("loaded")}
          onError={() => setShown("failed")}
          className={`absolute inset-0 ${shown === "loaded" ? "" : "opacity-0"}`}
        />
      ) : null}
    </span>
  );
}

/** What the desktop sidebar tells the account about itself. */
export interface SidebarPlace {
  collapsed: boolean;
  /** The sidebar's tooltip for an icon that shows no text. */
  tooltip: (label: string) => React.DOMAttributes<HTMLElement>;
  hideTooltip: () => void;
}

/**
 * The signed-in account: a button that opens the role and "Sign out".
 * Nothing while the account is unknown or signed out. In the top bar the panel
 * opens downwards, in the sidebar's bottom bar upwards.
 */
export function Account({
  sidebar,
}: {
  sidebar?: SidebarPlace;
}): React.JSX.Element | null {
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
  // The sidebar stays across pages: a new page, or the collapsed width, shows
  // a failure again, and a new page closes the panel.
  const pathname = usePathname();
  const place = sidebar ? `${pathname} ${sidebar.collapsed}` : "";
  const [seenPlace, setSeenPlace] = useState(place);
  if (place !== seenPlace) {
    setSeenPlace(place);
    if (failed) setOpen(true);
    else if (!seenPlace.startsWith(`${pathname} `)) setOpen(false);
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
  const { login, role, github_id, demo_mode } = state.me;
  // Demo ids are made up and can be those of real people on GitHub.
  const githubId = demo_mode ? undefined : github_id;
  const collapsed = sidebar?.collapsed ?? false;
  const Chevron = sidebar ? ChevronUp : ChevronDown;

  return (
    <div
      ref={rootRef}
      className={`relative min-w-0 text-sm font-normal ${sidebar && !collapsed ? "flex-1" : ""}`}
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
        {...(collapsed && !open
          ? sidebar?.tooltip(`Signed in as ${login}`)
          : {})}
        onClick={() => {
          sidebar?.hideTooltip();
          setOpen((value) => !value);
        }}
        className={
          collapsed
            ? "muted block rounded-lg p-2 hover:bg-[var(--surface-subtle)]"
            : `flex w-full items-center gap-1.5 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] px-3 font-semibold hover:bg-[var(--surface-subtle)] ${sidebar ? "min-h-8" : "min-h-10 max-w-40"}`
        }
      >
        {/* The top bar has no room for it beside the login. */}
        {sidebar ? (
          <Avatar
            key={githubId}
            githubId={githubId}
            login={login}
            small={collapsed}
          />
        ) : null}
        <span className="sr-only">Signed in as </span>
        <span className={collapsed ? "sr-only" : "truncate"}>{login}</span>
        {collapsed ? null : (
          <Chevron aria-hidden="true" size={14} className="ml-auto shrink-0" />
        )}
      </button>
      <div
        id={panelId}
        hidden={!open}
        className={`surface shell-border absolute z-30 max-w-[calc(100vw-2rem)] rounded-xl border p-3 text-left shadow-lg ${sidebar ? "bottom-full left-0 mb-1 w-56" : "right-0 top-full mt-1 w-60"}`}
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
