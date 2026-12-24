import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Page not found" };
export default function NotFound(): React.JSX.Element {
  return (
    <main className="mx-auto max-w-2xl p-10">
      <h1 className="text-3xl font-bold">Page not found</h1>
      <p className="muted my-6">This page is not available.</p>
      <Link className="underline" href="/">
        Return to overview
      </Link>
    </main>
  );
}
