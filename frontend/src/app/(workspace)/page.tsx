import { PageHeader } from "@/shared/components/layout/PageHeader";
import { Panel } from "@/shared/components/ui/Panel";
export default function HomePage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Overview"
        description="A shared place for your team's engineering insights."
      />
      <Panel>
        <h2 className="text-xl font-semibold">
          Repository data is not yet available
        </h2>
        <p className="muted mt-3 max-w-2xl leading-relaxed">
          Dashboards and collaboration reports are not available yet.
        </p>
      </Panel>
    </>
  );
}
