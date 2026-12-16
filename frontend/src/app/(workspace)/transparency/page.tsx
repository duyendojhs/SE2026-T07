import { TransparencyView } from "@/features/transparency/TransparencyView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export default function TransparencyPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Transparency"
        description="Verify the append-only audit hash chain and inspect recent audit actions."
      />
      <TransparencyView />
    </>
  );
}
