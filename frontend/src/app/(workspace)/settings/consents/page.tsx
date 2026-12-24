import type { Metadata } from "next";
import { ConsentsView } from "@/features/consents/ConsentsView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Consents" };

export default function ConsentsPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Consents"
        description="Opt in or withdraw each consent scope. Nothing is granted by default and every change is audited."
      />
      <ConsentsView />
    </>
  );
}
