import Link from "next/link";
import { CookieSettingsButton } from "./CookieSettings";

const LINKS = [
  { href: "/privacy", label: "Privacy" },
  { href: "/transparency", label: "Transparency" },
  { href: "/settings/consents", label: "Consents" },
] as const;

export function Footer(): React.JSX.Element {
  return (
    <footer className="surface shell-border flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t px-4 py-3 text-xs sm:px-6">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="shell-border flex items-center gap-2 rounded-full border px-3 py-1">
          <span
            aria-hidden="true"
            className="size-1.5 shrink-0 rounded-full bg-[var(--success)]"
          />
          Metadata only · No source code
        </p>
        <CookieSettingsButton className="muted inline-flex min-h-10 items-center underline sm:min-h-6" />
      </div>
      <nav aria-label="Privacy and data">
        <ul className="flex flex-wrap gap-x-5">
          {LINKS.map(({ href, label }) => (
            <li key={href}>
              <Link
                href={href}
                className="muted inline-flex min-h-10 items-center hover:underline sm:min-h-6"
              >
                {label}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
    </footer>
  );
}
