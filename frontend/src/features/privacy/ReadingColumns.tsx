"use client";

import { useState, type ReactNode } from "react";
import {
  Contents,
  type ContentsItem,
} from "@/shared/components/layout/Contents";

/**
 * The introduction, the contents and the sections. From `xl` on the contents
 * stand beside the text and can be hidden; the text then moves to the middle
 * without changing its width, so its lines and the reading position stay.
 */
export function ReadingColumns({
  items,
  introduction,
  sections,
}: {
  items: ContentsItem[];
  introduction: ReactNode;
  sections: ReactNode;
}): React.JSX.Element {
  const [open, setOpen] = useState(true);
  const text = `min-w-0 max-w-[60ch] xl:col-start-1 ${
    open ? "" : "xl:col-span-2 xl:mx-auto xl:w-full"
  }`;
  return (
    <div className="text-sm sm:text-base xl:grid xl:grid-cols-[minmax(0,1fr)_15rem] xl:gap-x-10">
      <div className={`${text} space-y-3 xl:row-start-1`}>{introduction}</div>
      <div
        className={`mt-6 max-w-[60ch] xl:col-start-2 xl:row-span-2 xl:row-start-1 xl:mt-0 xl:max-w-none ${
          open ? "" : "xl:pointer-events-none"
        }`}
      >
        <Contents
          items={items}
          framed
          toggle={{ open, onToggle: () => setOpen((value) => !value) }}
        />
      </div>
      <div className={`${text} mt-8 space-y-10 xl:row-start-2`}>{sections}</div>
    </div>
  );
}
