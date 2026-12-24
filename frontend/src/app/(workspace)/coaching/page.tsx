import type { Metadata } from "next";
import { CoachingView } from "@/features/coaching/CoachingView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Coaching" };

export default function CoachingPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Coaching"
        description="Team-level working agreements and intervention ledger with 21-day before/after cycle-time checks. No per-person scores or rankings."
      />
      <CoachingView />
    </>
  );
}
