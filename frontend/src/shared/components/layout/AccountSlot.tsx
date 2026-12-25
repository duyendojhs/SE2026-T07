"use client";

import { useSyncExternalStore } from "react";
import { Account } from "./Account";

const DESKTOP = "(min-width: 1024px)";

function subscribe(onChange: () => void): () => void {
  const media = window.matchMedia(DESKTOP);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

/**
 * The account button has two places, the top bar and the page header. Only the
 * one for this screen width is rendered.
 */
export function AccountSlot({
  place,
}: {
  place: "bar" | "page";
}): React.JSX.Element | null {
  const desktop = useSyncExternalStore(
    subscribe,
    () => window.matchMedia(DESKTOP).matches,
    () => false,
  );
  return desktop === (place === "page") ? <Account /> : null;
}
