"use client";

import { useEffect, useState } from "react";

// A heading this far down the window, or higher, has been reached.
const REACHED = 120;

/**
 * The contents of the statement. With a script it also marks the section being
 * read; the links work without one.
 */
export function ContentsNav({
  sections,
}: {
  sections: { id: string; title: string }[];
}): React.JSX.Element {
  const [current, setCurrent] = useState<string | null>(null);

  useEffect(() => {
    const update = (): void => {
      const top = (id: string): number =>
        document.getElementById(id)?.getBoundingClientRect().top ?? Infinity;
      let found = sections[0].id;
      for (const { id } of sections) if (top(id) <= REACHED) found = id;
      // The last sections may be too short to ever reach the top.
      const page = document.documentElement;
      if (window.innerHeight + window.scrollY >= page.scrollHeight - 2) {
        const asked = window.location.hash.slice(1);
        found =
          sections.some(({ id }) => id === asked) && top(asked) >= 0
            ? asked
            : sections[sections.length - 1].id;
      }
      setCurrent(found);
    };
    const frame = requestAnimationFrame(update);
    const events = ["scroll", "resize", "hashchange"] as const;
    for (const name of events) {
      window.addEventListener(name, update, { passive: true });
    }
    return () => {
      cancelAnimationFrame(frame);
      for (const name of events) window.removeEventListener(name, update);
    };
  }, [sections]);

  return (
    <nav
      aria-label="Contents"
      className="rounded-lg border border-[var(--border)] p-4 xl:sticky xl:top-4 xl:max-h-[calc(100dvh-2rem)] xl:overflow-y-auto xl:rounded-none xl:border-0 xl:p-1"
    >
      <p className="font-semibold">Contents</p>
      <ul className="mt-1 text-sm sm:columns-2 sm:gap-x-6 xl:columns-1">
        {sections.map((section) => (
          <li key={section.id} className="break-inside-avoid">
            <a
              href={`#${section.id}`}
              aria-current={current === section.id ? "location" : undefined}
              className="flex min-h-10 items-center py-1 text-[var(--muted)] hover:text-[var(--foreground)] hover:underline sm:min-h-6 xl:border-l-2 xl:border-[var(--border)] xl:pl-3 xl:aria-[current]:border-[var(--primary)] xl:aria-[current]:font-semibold xl:aria-[current]:text-[var(--primary)]"
            >
              {section.title}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
