"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useMe } from "@/shared/api/session";
import { ProductMark } from "@/shared/components/ui/ProductMark";

/**
 * The home address shows the sign-in page to a signed-out person, never the
 * frame. The session cookie belongs to the API, so only the browser can know:
 * until /me has answered, a neutral screen stands at "/".
 */
export function HomeGate({
  children,
}: {
  /** The application frame. */
  children: React.ReactNode;
}): React.ReactNode {
  const home = usePathname() === "/";
  const { status } = useMe().state;
  const signedOut = status === "unauthorized";
  // Once drawn, the frame stays while /me is asked again: on the next page and
  // for Retry. A 401 takes that back.
  const [framed, setFramed] = useState(!home);
  const next = signedOut ? false : framed || !home || status !== "loading";
  if (next !== framed) setFramed(next);
  const leaving = home && signedOut;
  const router = useRouter();
  useEffect(() => {
    // Replaced, so that Back does not return to a page that sends on again.
    if (leaving) router.replace("/login");
  }, [leaving, router]);

  if (!home || next) return children;
  return (
    <main className="flex min-h-dvh items-center justify-center">
      <ProductMark className="size-10" />
      <p role="status" className="sr-only">
        Loading
      </p>
    </main>
  );
}
