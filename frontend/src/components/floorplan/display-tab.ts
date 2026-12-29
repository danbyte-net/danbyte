// The Display menu's tabs (display-menu.tsx). 2D and 3D have the same three
// places under their own names, so a change of view stays in its tab.

export const DISPLAY_TABS = ["objects", "cables", "room"] as const
export type DisplayTab = (typeof DISPLAY_TABS)[number]

export const DISPLAY_TAB_KEY = "danbyte:floorplan-display-tab"

export function tabLabel(tab: DisplayTab, view3d: boolean): string {
  if (tab === "cables") return "Cables"
  if (tab === "objects") return view3d ? "Racks" : "Objects"
  return view3d ? "Room" : "Plan"
}

/** The tab open last in this browser. */
export function readDisplayTab(): DisplayTab {
  try {
    const v = window.localStorage.getItem(DISPLAY_TAB_KEY)
    return DISPLAY_TABS.find((t) => t === v) ?? "objects"
  } catch {
    return "objects"
  }
}

export function storeDisplayTab(tab: DisplayTab): void {
  try {
    window.localStorage.setItem(DISPLAY_TAB_KEY, tab)
  } catch {
    // Storage blocked - the menu keeps the tab while it is mounted.
  }
}
