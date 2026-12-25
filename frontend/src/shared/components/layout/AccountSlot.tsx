"use client";

import { useSyncExternalStore } from "react";
import { Account, type SidebarPlace } from "./Account";

const DESKTOP = "(min-width: 1024px)";

function subscribe(onChange: () => void): () => void {
  const media = window.matchMedia(DESKTOP);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

/**
 * The account button has two places, the top bar on a phone and the sidebar on
 * a desktop. Only the one for this screen width is rendered.
 */
export function AccountSlot({
  sidebar,
}: {
  /** Given by the sidebar; without it this is the top bar. */
  sidebar?: SidebarPlace;
}): React.JSX.Element | null {
  const desktop = useSyncExternalStore(
    subscribe,
    () => window.matchMedia(DESKTOP).matches,
    () => false,
  );
  return desktop === (sidebar !== undefined) ? (
    <Account sidebar={sidebar} />
  ) : null;
}
