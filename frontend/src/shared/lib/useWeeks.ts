"use client";

import { useSearchParams } from "next/navigation";

export const WINDOWS = [4, 8, 22] as const;
export type Weeks = (typeof WINDOWS)[number];
export const DEFAULT_WEEKS: Weeks = 8;

/** The time window, kept in the address so that Back and reload keep it. */
export function useWeeks(): [Weeks, (weeks: Weeks) => void] {
  const raw = useSearchParams()?.get("weeks");
  const weeks = WINDOWS.find((value) => String(value) === raw) ?? DEFAULT_WEEKS;

  function choose(next: Weeks): void {
    if (next === weeks) return;
    const url = new URL(window.location.href);
    if (next === DEFAULT_WEEKS) url.searchParams.delete("weeks");
    else url.searchParams.set("weeks", String(next));
    window.history.pushState(null, "", url);
  }

  return [weeks, choose];
}
