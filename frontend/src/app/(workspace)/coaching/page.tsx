import type { Metadata } from "next";
import { CoachingView } from "@/features/coaching/CoachingView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Coaching" };

export default function CoachingPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Coaching"
        description="Working agreements and interventions, compared 21 days before and after."
      />
      <CoachingView />
    </>
  );
}
