/**
 * The one optional thing kept in the browser. The stored value is also the
 * permission: nothing is written unless the user allowed it, and taking the
 * permission back deletes it.
 */
export const SIDEBAR_KEY = "gpc.sidebar";

type Stored = "collapsed" | "expanded";

export interface Preference {
  /** False when the browser does not let the page use its storage. */
  available: boolean;
  value: Stored | null;
}

export function readPreference(): Preference {
  try {
    const raw = window.localStorage.getItem(SIDEBAR_KEY);
    const value = raw === "collapsed" || raw === "expanded" ? raw : null;
    return { available: true, value };
  } catch {
    return { available: false, value: null };
  }
}

/** Stores the state. False when the browser refused. */
export function savePreference(collapsed: boolean): boolean {
  try {
    window.localStorage.setItem(
      SIDEBAR_KEY,
      collapsed ? "collapsed" : "expanded",
    );
    return true;
  } catch {
    return false;
  }
}

export function forgetPreference(): boolean {
  try {
    window.localStorage.removeItem(SIDEBAR_KEY);
    return true;
  } catch {
    return false;
  }
}

/**
 * Runs in the document head, so that a collapsed sidebar has its width before
 * anything is drawn. The server cannot know it: the value is not a cookie.
 */
export const RESTORE_SIDEBAR_SCRIPT = `try{if(localStorage.getItem(${JSON.stringify(SIDEBAR_KEY)})==="collapsed")document.documentElement.setAttribute("data-sidebar","collapsed")}catch(e){}`;
