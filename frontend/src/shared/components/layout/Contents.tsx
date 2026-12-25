"use client";
import { useEffect, useState } from "react";

export interface ContentsItem {
  /** The id of the section element on the page. */
  id: string;
  label: string;
}

/** Links to the sections of a long page, on wide screens only. */
export function Contents({
  items,
}: {
  items: readonly ContentsItem[];
}): React.JSX.Element {
  const [current, setCurrent] = useState(items[0]?.id);

  useEffect(() => {
    const inView = new Set<string>();
    // A short last section never reaches the upper part of the window.
    const atEnd = (): boolean =>
      window.scrollY > 0 &&
      window.innerHeight + window.scrollY >=
        document.documentElement.scrollHeight - 2;
    const mark = (): void => {
      // Between two marks the last one stays.
      const first = items.find((item) => inView.has(item.id));
      const next = atEnd() ? items.at(-1) : first;
      if (next) setCurrent(next.id);
    };
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) inView.add(entry.target.id);
          else inView.delete(entry.target.id);
        }
        mark();
      },
      // The upper part of the window is where the reader is.
      { rootMargin: "0px 0px -60% 0px" },
    );
    for (const { id } of items) {
      const section = document.getElementById(id);
      if (section) observer.observe(section);
    }
    window.addEventListener("scroll", mark, { passive: true });
    return () => {
      window.removeEventListener("scroll", mark);
      observer.disconnect();
    };
  }, [items]);

  return (
    <nav
      aria-label="Contents"
      className="sticky top-6 hidden w-48 shrink-0 self-start text-sm xl:block"
    >
      <p className="mb-2 font-semibold">Contents</p>
      <ul className="shell-border border-l">
        {items.map(({ id, label }) => (
          <li key={id}>
            <a
              href={`#${id}`}
              // A page that does not scroll moves no mark by itself.
              onClick={() => setCurrent(id)}
              aria-current={id === current ? "location" : undefined}
              className="muted -ml-px block border-l-2 border-transparent py-1 pl-3 aria-[current]:border-[var(--primary)] aria-[current]:font-semibold aria-[current]:text-[var(--primary)]"
            >
              {label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
