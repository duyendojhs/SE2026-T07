"use client";

import { useEffect, useId, useRef } from "react";
import { X } from "lucide-react";

/** A modal built on the native element. Escape and the backdrop close it. */
export function Dialog({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
}): React.JSX.Element {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  // A drag between the content and the backdrop ends in a click on the dialog,
  // so a click only closes when it was pressed and released on the backdrop.
  const pressedOutside = useRef(false);
  const releasedOutside = useRef(false);

  useEffect(() => {
    const element = dialog.current;
    if (!open || !element) return;
    const opener = document.activeElement;
    const overflow = document.body.style.overflow;
    element.showModal();
    document.body.style.overflow = "hidden";
    return () => {
      element.close();
      document.body.style.overflow = overflow;
      if (opener instanceof HTMLElement) opener.focus();
    };
  }, [open]);

  return (
    <dialog
      ref={dialog}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      // The browser can close it without a cancel event, on a second Escape.
      onClose={(event) => {
        if (open && !event.currentTarget.open) onClose();
      }}
      onPointerDown={(event) => {
        pressedOutside.current = event.target === event.currentTarget;
      }}
      onPointerUp={(event) => {
        releasedOutside.current = event.target === event.currentTarget;
      }}
      onClick={() => {
        if (pressedOutside.current && releasedOutside.current) onClose();
        pressedOutside.current = false;
        releasedOutside.current = false;
      }}
      className="surface m-auto w-[32rem] max-w-[calc(100vw-2rem)] rounded-xl border-0 p-0 text-[var(--foreground)] shadow-xl"
    >
      {open ? (
        <div className="p-5 sm:p-6">
          <div className="flex items-start justify-between gap-4">
            <h2 id={titleId} className="text-base font-semibold">
              {title}
            </h2>
            <button
              type="button"
              aria-label="Close"
              onClick={onClose}
              className="-m-2 rounded-lg p-2 hover:bg-[var(--surface-subtle)]"
            >
              <X aria-hidden="true" size={20} />
            </button>
          </div>
          <div className="mt-3">{children}</div>
        </div>
      ) : null}
    </dialog>
  );
}
