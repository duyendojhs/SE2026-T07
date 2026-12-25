import { CookieSettingsButton } from "@/shared/components/layout/CookieSettings";
import { Badge } from "@/shared/components/ui/Badge";
import { Panel } from "@/shared/components/ui/Panel";
import { BROWSER_STORAGE } from "@/shared/lib/browserStorage";

// Each line rests on a sentence of PRIVACY.md; the page test checks them.
const HIGHLIGHTS = [
  {
    title: "No source code",
    text: "Source code, patches and diffs are never stored.",
  },
  {
    title: "Opt-in only",
    text: "Four permissions, all off until you grant them. You can withdraw each one.",
  },
  {
    title: "24-hour deletion target",
    text: "For personal data after you withdraw repository activity. It is not guaranteed, and some copies can remain.",
  },
  {
    title: "No grades or rankings",
    text: "Individual students are never graded, ranked or scored.",
  },
];

export function PrivacyOverview(): React.JSX.Element {
  return (
    <>
      <div>
        <ul
          aria-label="Highlights"
          className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2 lg:grid-cols-4"
        >
          {HIGHLIGHTS.map((item) => (
            <li
              key={item.title}
              className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 text-sm"
            >
              <p className="font-semibold">{item.title}</p>
              <p className="muted mt-1">{item.text}</p>
            </li>
          ))}
        </ul>
        <p className="muted mt-2 text-sm">
          A short guide only: the full statement below is what counts.
        </p>
      </div>
      <Panel>
        <h2 id="browser-storage" className="text-base font-semibold">
          What your browser stores
        </h2>
        <ul aria-labelledby="browser-storage" className="mt-3 text-sm">
          {BROWSER_STORAGE.map((item) => (
            <li
              key={item.title}
              className="border-t border-[var(--border)] py-3 first:border-t-0"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-semibold">{item.title}</h3>
                <Badge
                  tone={item.status === "Always active" ? "success" : "neutral"}
                >
                  {item.status}
                </Badge>
              </div>
              <p className="muted mt-1 max-w-[72ch]">{item.text}</p>
            </li>
          ))}
        </ul>
        <CookieSettingsButton className="mt-2 inline-flex min-h-10 items-center rounded-lg border border-[var(--control-border)] px-3 text-sm font-semibold hover:bg-[var(--surface-subtle)]">
          Change cookie settings
        </CookieSettingsButton>
      </Panel>
    </>
  );
}
