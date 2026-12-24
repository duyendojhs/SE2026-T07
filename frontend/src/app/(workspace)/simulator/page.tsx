import { SimulatorPanel } from "@/features/simulator/SimulatorPanel";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export default function SimulatorPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Scenario simulator"
        description="Explore a hypothetical 24-hour first-review scenario using aggregate metadata."
      />
      <SimulatorPanel />
    </>
  );
}
