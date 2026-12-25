import type { Metadata } from "next";
import Link from "next/link";
import { PrivacyDocument } from "@/features/privacy/PrivacyDocument";
import { PrivacyOverview } from "@/features/privacy/PrivacyOverview";
import { PageHeader } from "@/shared/components/layout/PageHeader";
import { Panel } from "@/shared/components/ui/Panel";

export const metadata: Metadata = { title: "Privacy" };

export const dynamic = "force-static";

const CANONICAL_PRIVACY_URL =
  "https://github.com/duyendojhs/SE2026-T07/blob/main/PRIVACY.md";

interface BuiltinFs {
  readFileSync(path: string, encoding: string): string;
}

interface BuiltinPath {
  join(...parts: string[]): string;
}

function readPrivacyMarkdown(): string {
  // Node builtins are loaded at runtime on the server so the static
  // module graph stays free of unresolved "node:" imports.
  const loader = process as unknown as {
    getBuiltinModule?: (id: string) => unknown;
  };
  if (typeof loader.getBuiltinModule !== "function") {
    throw new Error("Node builtin loader is unavailable");
  }
  const fs = loader.getBuiltinModule("fs") as BuiltinFs;
  const pathModule = loader.getBuiltinModule("path") as BuiltinPath;
  const file = pathModule.join(process.cwd(), "content", "PRIVACY.md");
  return fs.readFileSync(file, "utf8");
}

export default function PrivacyPage(): React.JSX.Element {
  const markdown = readPrivacyMarkdown();
  return (
    <>
      <PageHeader
        title="Privacy"
        description="Metadata-only ingestion, consent scopes, withdrawal effects, retention, and audit guarantees."
      />
      <div className="space-y-6">
        <PrivacyOverview />
        <Panel>
          <article aria-label="Privacy statement">
            <PrivacyDocument markdown={markdown} />
          </article>
        </Panel>
        <Panel>
          <h2 className="text-base font-semibold">Related records</h2>
          <nav
            aria-label="Privacy related links"
            className="mt-3 space-y-2 text-sm sm:text-base"
          >
            <p className="max-w-[72ch] leading-relaxed">
              Source of truth:{" "}
              <a
                href={CANONICAL_PRIVACY_URL}
                rel="noopener noreferrer"
                className="text-[var(--primary)] underline underline-offset-2"
              >
                Read the published policy on GitHub
              </a>
              .
            </p>
            <p className="max-w-[72ch] leading-relaxed">
              Workspace verification:{" "}
              <Link
                href="/transparency#audit-verification"
                className="text-[var(--primary)] underline underline-offset-2"
              >
                Audit log check
              </Link>
              . Viewing workspace-specific audit results requires authorized
              access.
            </p>
          </nav>
        </Panel>
      </div>
    </>
  );
}
