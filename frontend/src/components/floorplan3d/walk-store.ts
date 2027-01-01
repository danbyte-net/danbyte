import { useSyncExternalStore } from "react"

/**
 * Whether someone is walking in the 3D room, and how far the view is zoomed
 * in: for the toolbar, the hint and the cross on the screen. Not a camera
 * mode (lib/camera-mode): it is never kept, and only one room is open at a
 * time.
 */
export interface WalkShown {
  on: boolean
  /** "2.5x" while zoomed in, else null. */
  zoom: string | null
}

const OFF: WalkShown = { on: false, zoom: null }
let shown = OFF
const listeners = new Set<() => void>()

export function showWalk(next: WalkShown): void {
  if (next.on === shown.on && next.zoom === shown.zoom) return
  shown = next.on ? next : OFF
  for (const l of listeners) l()
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}
const get = () => shown

export const readWalk = get

export function useWalk(): WalkShown {
  return useSyncExternalStore(subscribe, get, () => OFF)
}

// Whether the legend with Walk's controls is open. H folds it: the mouse is
// held while one walks, so its Hide button is out of reach.
const LEGEND_KEY = "floorplan:3d-walk-legend"
let legendOpen: boolean | null = null

function readLegendOpen(): boolean {
  if (legendOpen === null) {
    try {
      legendOpen = localStorage.getItem(LEGEND_KEY) !== "closed"
    } catch {
      legendOpen = true
    }
  }
  return legendOpen
}

export function setWalkLegend(open: boolean): void {
  legendOpen = open
  try {
    localStorage.setItem(LEGEND_KEY, open ? "open" : "closed")
  } catch {
    /* blocked storage: the choice lasts this visit */
  }
  for (const l of listeners) l()
}

export const toggleWalkLegend = () => setWalkLegend(!readLegendOpen())

export function useWalkLegend(): boolean {
  return useSyncExternalStore(subscribe, readLegendOpen, () => true)
}
