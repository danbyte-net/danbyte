/** What the 3D building draws: every level (upper ones as outlines), the
 * levels up to the active one, or the active one only. The viewer's last
 * choice is kept in this browser, for every building. */
export type LevelMode = "all" | "upto" | "only"

export const LEVEL_MODE_KEY = "danbyte.floorplan.levels"

export function readLevelMode(): LevelMode {
  try {
    const v = window.localStorage.getItem(LEVEL_MODE_KEY)
    return v === "all" || v === "upto" ? v : "only"
  } catch {
    return "only"
  }
}

export function storeLevelMode(mode: LevelMode): void {
  try {
    window.localStorage.setItem(LEVEL_MODE_KEY, mode)
  } catch {
    // Storage blocked: the choice still holds until the page is left.
  }
}

/** A card at the top left of a plan: beside the Levels panel when that is
 * there (level-panel.tsx). */
export const BESIDE_LEVELS =
  "left-3 group-has-[[data-level-panel]]/plan:left-[11.5rem]"
