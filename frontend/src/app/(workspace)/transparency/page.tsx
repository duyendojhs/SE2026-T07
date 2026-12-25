import type { Metadata } from "next";
import { TransparencyView } from "@/features/transparency/TransparencyView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Transparency" };

export default function TransparencyPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Transparency"
        description="Check that the audit log still fits together and see what was done recently."
      />
      <TransparencyView />
    </>
  );
}
