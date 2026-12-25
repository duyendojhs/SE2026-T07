import { useRef } from "react";

/**
 * Handlers that close a `<dialog>` on a click on its backdrop. A drag between
 * the content and the backdrop ends in a click on the dialog too, so the click
 * only counts when it was pressed and released on the backdrop.
 */
export function useBackdropClose(
  onClose: () => void,
): React.DialogHTMLAttributes<HTMLDialogElement> {
  const pressedOutside = useRef(false);
  const releasedOutside = useRef(false);
  return {
    onPointerDown: (event) => {
      pressedOutside.current = event.target === event.currentTarget;
    },
    onPointerUp: (event) => {
      releasedOutside.current = event.target === event.currentTarget;
    },
    onClick: () => {
      if (pressedOutside.current && releasedOutside.current) onClose();
      pressedOutside.current = false;
      releasedOutside.current = false;
    },
  };
}
