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
          The foundation is ready for what comes next
        </h2>
        <p className="muted mt-3 max-w-2xl leading-relaxed">
          This workspace currently provides navigation and layout. Repository
          connections, dashboards and collaboration reports are not available
          yet.
        </p>
        <p className="muted mt-4 text-sm">
          No repository data is connected or displayed.
        </p>
      </Panel>
    </>
  );
}
