import { PulseView } from "@/features/pulse/PulseView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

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
