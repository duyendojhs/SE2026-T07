"use client";

import { useMe } from "@/shared/api/session";

/** The signed-in account. Nothing while it is unknown or signed out. */
export function Account(): React.JSX.Element | null {
  const { state } = useMe();
  if (state.status !== "ready" && state.status !== "not-authorized")
    return null;
  const { login, role } = state.me;

  return (
    <div className="ml-auto flex max-w-full items-center gap-3">
      <p className="min-w-0 text-right text-sm leading-tight">
        <span className="sr-only">Signed in as </span>
        <span className="block font-semibold [overflow-wrap:anywhere]">
          {login}
        </span>
        <span className="muted block">{role}</span>
      </p>
    </div>
  );
}
