/**
 * Whether somebody is at the page: the mouse, the wheel or the keyboard was
 * used in the last minute. `api()` says so with a header, and that is all
 * "last seen" is made of (`auth_api/last_seen.py`): a page left open that
 * refreshes by itself is nobody being there.
 */
export const ACTIVE_HEADER = "X-Danbyte-Active"
const RECENT = 60_000

let last = -Infinity

if (typeof window !== "undefined")
  for (const kind of ["pointerdown", "pointermove", "wheel", "keydown"])
    window.addEventListener(kind, () => (last = Date.now()), {
      passive: true,
      capture: true,
    })

export const isActive = () => Date.now() - last < RECENT
