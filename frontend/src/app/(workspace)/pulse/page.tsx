import type { Metadata } from "next";
import { PulseView } from "@/features/pulse/PulseView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Weekly pulse" };

export default function PulsePage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Weekly pulse"
        description="Compare team feedback with the last 21 days of team activity. Results appear only when at least 3 teammates respond."
      />
      <PulseView />
    </>
  );
}
