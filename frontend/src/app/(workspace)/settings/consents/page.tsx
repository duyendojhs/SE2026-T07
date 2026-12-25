import type { Metadata } from "next";
import { ConsentsView } from "@/features/consents/ConsentsView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Consents" };

export default function ConsentsPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Consents"
        description="Every change is recorded in the audit log. Team pages work even if you agree to nothing."
      />
      <ConsentsView />
    </>
  );
}
