"use client";

import { useState, type ReactNode } from "react";
import {
  Contents,
  type ContentsItem,
} from "@/shared/components/layout/Contents";

/**
 * The introduction, the contents and the sections. From `xl` on the contents
 * stand beside the text, the two together in the middle of the card, and can
 * be hidden; the text then moves to the middle without changing its width, so
 * its lines and the reading position stay.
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
  // Hidden, the text keeps the width it has beside the contents: the pair
  // less the 17rem column and the 4rem gap.
  const text = `mx-auto w-full min-w-0 max-w-[42rem] xl:col-start-1 ${
    open ? "" : "xl:col-span-2 xl:max-w-[min(42rem,calc(100%-21rem))]"
  }`;
  return (
    <div className="text-base leading-[1.65] sm:text-[1.0625rem] xl:grid xl:grid-cols-[minmax(0,42rem)_17rem] xl:justify-center xl:gap-x-16">
      <div className={`${text} space-y-3 xl:row-start-1`}>{introduction}</div>
      <div
        className={`mx-auto mt-6 max-w-[42rem] xl:col-start-2 xl:row-span-2 xl:row-start-1 xl:mx-0 xl:mt-0 xl:w-full ${
          open ? "" : "xl:pointer-events-none"
        }`}
      >
        <Contents
          items={items}
          framed
          from={0.2}
          toggle={{ open, onToggle: () => setOpen((value) => !value) }}
        />
      </div>
      <div className={`${text} mt-8 space-y-10 xl:row-start-2`}>{sections}</div>
    </div>
  );
}
