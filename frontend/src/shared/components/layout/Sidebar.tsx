"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { GitFork } from "lucide-react";
import { navigation } from "@/shared/config/navigation";
export function Sidebar({
  onNavigate,
}: {
  onNavigate?: () => void;
}): React.JSX.Element {
  const pathname = usePathname();
  return (
    <div className="flex min-h-full flex-col gap-8 p-6">
      <div className="flex items-center gap-3 pr-8">
        <GitFork aria-hidden="true" />
        <span className="font-bold">
          GitHub
          <br />
          Project Coach
        </span>
      </div>
      <nav aria-label="Main navigation">
        {navigation.map(({ href, label }) => (
          <Link
            className="nav-link"
            key={href}
            href={href}
            aria-current={
              pathname === href ||
              (href !== "/" && pathname.startsWith(`${href}/`))
                ? "page"
                : undefined
            }
            onClick={onNavigate}
          >
            {label}
          </Link>
        ))}
      </nav>
      <p className="muted mt-auto text-sm">
        Metadata-only collaboration insights
      </p>
    </div>
  );
}
