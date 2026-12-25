"use client";
import { useEffect, useState } from "react";
import { ContentsButton } from "./ContentsButton";

export interface ContentsItem {
  /** The id of the section on the page, or of its heading. */
  id: string;
  label: string;
}

/**
 * Links to the sections of a long page, with the section being read marked. It
 * watches the element of each id, or the section around it.
 */
export function Contents({
  items,
  framed = false,
  toggle,
  from = 0,
}: {
  items: readonly ContentsItem[];
  /** Below `xl` the list stands in a quiet frame; without this it is hidden. */
  framed?: boolean;
  /** A button beside the title that hides the list and keeps its own place. */
  toggle?: { open: boolean; onToggle: () => void };
  /**
   * How far down the window, as a share of its height, the reader is taken to
   * be. Above it the last lines of the section before do not count.
   */
  from?: number;
}): React.JSX.Element {
  const [current, setCurrent] = useState(items[0]?.id);

  useEffect(() => {
    if (typeof IntersectionObserver !== "function") return;
    const watched = new Map<Element, string>();
    const inView = new Set<string>();
    // A short last section never reaches the upper part of the window.
    const atEnd = (): boolean =>
      window.scrollY > 0 &&
      window.innerHeight + window.scrollY >=
        document.documentElement.scrollHeight - 2;
    const mark = (): void => {
      // Between two marks the last one stays.
      const first = items.find((item) => inView.has(item.id));
      // The one asked for and its heading: a short one may end above the
      // reading band, or never get up to it at the end of the page.
      const asked = items.find(
        (item) => `#${item.id}` === window.location.hash,
      );
      const top =
        (asked &&
          document.getElementById(asked.id)?.getBoundingClientRect().top) ??
        -1;
      let next = first;
      if (atEnd()) next = top >= 0 ? asked : items.at(-1);
      else if (top >= 0 && top <= window.innerHeight * from) next = asked;
      if (next) setCurrent(next.id);
    };
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const id = watched.get(entry.target)!;
          if (entry.isIntersecting) inView.add(id);
          else inView.delete(id);
        }
        mark();
      },
      // The upper part of the window is where the reader is.
      { rootMargin: `-${from * 100}% 0px -60% 0px` },
    );
    for (const { id } of items) {
      const target = document.getElementById(id);
      const section = target?.closest("section") ?? target;
      if (section) {
        watched.set(section, id);
        observer.observe(section);
      }
    }
    window.addEventListener("scroll", mark, { passive: true });
    return () => {
      window.removeEventListener("scroll", mark);
      observer.disconnect();
    };
  }, [items, from]);

  const hidden = toggle && !toggle.open ? "xl:invisible" : "";
  return (
    <nav
      aria-label="Contents"
      className={`text-sm xl:sticky xl:top-6 xl:self-start ${
        framed
          ? `rounded-lg border border-[var(--border)] p-4 xl:rounded-none xl:border-0 xl:p-0`
          : "hidden w-48 shrink-0 xl:block"
      }`}
    >
      <div className="mb-2 flex items-center justify-between gap-2">
        <p className={`font-semibold ${hidden}`}>Contents</p>
        {toggle ? (
          <ContentsButton
            open={toggle.open}
            onClick={toggle.onToggle}
            className="pointer-events-auto -my-2"
          />
        ) : null}
      </div>
      <ul
        className={`shell-border xl:border-l ${
          framed ? "sm:columns-2 sm:gap-x-6 xl:columns-1" : ""
        } ${hidden}`}
      >
        {items.map(({ id, label }) => (
          <li key={id} className="break-inside-avoid">
            <a
              href={`#${id}`}
              // A page that does not scroll moves no mark by itself.
              onClick={() => setCurrent(id)}
              aria-current={id === current ? "location" : undefined}
              className={`muted block py-1 aria-[current]:font-semibold aria-[current]:text-[var(--primary)] xl:-ml-px xl:border-l-2 xl:border-transparent xl:pl-3 xl:aria-[current]:border-[var(--primary)] ${
                framed
                  ? "max-xl:flex max-xl:min-h-10 max-xl:items-center sm:max-xl:min-h-6"
                  : ""
              }`}
            >
              {label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
