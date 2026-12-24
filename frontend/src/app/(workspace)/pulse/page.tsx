import type { Metadata } from "next";
import { PulseView } from "@/features/pulse/PulseView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Weekly pulse" };

export default function PulsePage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Weekly pulse"
        description="Optional 3-question team check-in. Results are shown as team-level averages only when at least 3 teammates respond."
      />
      <PulseView />
    </>
  );
}
