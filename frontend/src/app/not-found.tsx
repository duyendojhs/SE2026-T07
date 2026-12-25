import type { Metadata } from "next";
import { ButtonLink } from "@/shared/components/ui/Button";
import { StatePanel } from "@/shared/components/ui/StatePanel";
import { ProductMark } from "@/shared/components/ui/ProductMark";

export const metadata: Metadata = { title: "Page not found" };
export default function NotFound(): React.JSX.Element {
  return (
    <main
      id="main-content"
      className="mx-auto flex min-h-dvh w-full max-w-xl flex-col justify-center p-4 sm:p-6"
    >
      <StatePanel>
        {/* Outside the frame, so the mark says whose page this is. */}
        <ProductMark className="mb-4 size-11" />
        <h1 className="text-2xl font-bold">Page not found</h1>
        <p className="muted mt-3">
          The address may be wrong, or the page has moved.
        </p>
        <ButtonLink className="mt-5" href="/">
          Return to overview
        </ButtonLink>
      </StatePanel>
    </main>
  );
}
