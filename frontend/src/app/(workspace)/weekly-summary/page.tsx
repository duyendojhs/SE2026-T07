import type { Metadata } from "next";
import { WeeklySummaryView } from "@/features/weekly-summary/WeeklySummaryView";
import { PageHeader } from "@/shared/components/layout/PageHeader";

export const metadata: Metadata = { title: "Weekly summary" };

export default function WeeklySummaryPage(): React.JSX.Element {
  return (
    <>
      <PageHeader
        title="Weekly summary"
        description="A grounded narrative built only from code-computed facts, with citations and template fallback."
      />
      <WeeklySummaryView />
    </>
  );
}
