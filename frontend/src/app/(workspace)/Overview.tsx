"use client";

import { useState } from "react";
import { ConsentOnboarding } from "@/features/consents/ConsentOnboarding";
import { DashboardView } from "@/features/dashboard/DashboardView";

/** The dashboard, and above it the first choice of consents (#285). */
export function Overview(): React.JSX.Element {
  const [saved, setSaved] = useState(0);
  return (
    <>
      <ConsentOnboarding onSaved={() => setSaved((count) => count + 1)} />
      <DashboardView refresh={saved} />
    </>
  );
}
