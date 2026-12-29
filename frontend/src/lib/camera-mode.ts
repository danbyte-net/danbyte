import { useSyncExternalStore } from "react"

/**
 * What the mouse does in the 3D views. One choice for every 3D view, kept
 * in this browser:
 *
 * - `select`: a click selects the object, a drag turns the view.
 * - `look`: a click sets the centre the view turns about. Objects are not
 *   touched.
 *
 * Walk is not kept: it is one room's, for as long as somebody walks in it
 * (floorplan3d/walk-store.ts), and leaving it is back in the mode kept here.
 *
 * The camera rig reads the mode on each press (`readCameraMode`); toolbars
 * show and change it (`useCameraMode`, `setCameraMode`).
 */
export type CameraMode = "select" | "look"

export const CAMERA_MODE_KEY = "danbyte.camera3d.mode"

/**
 * What a plain left-drag does: turn the view, or move it. "Pan" was a mode
 * of its own once. Whoever had chosen it keeps it, as this: `readDragMoves`
 * is null for everybody else, who gets no button for it.
 */
export const DRAG_MOVES_KEY = "danbyte.camera3d.drag-moves"

const listeners = new Set<() => void>()
let mode: CameraMode | null = null
let dragMoves: boolean | null | undefined

function store(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // Storage blocked: the choice still holds until the page is left.
  }
}

function load(): void {
  mode = "select"
  dragMoves = null
  try {
    const saved = window.localStorage.getItem(CAMERA_MODE_KEY)
    const drag = window.localStorage.getItem(DRAG_MOVES_KEY)
    if (saved === "look") mode = "look"
    if (drag === "1" || drag === "0") dragMoves = drag === "1"
    else if (saved === "pan") {
      dragMoves = true
      store(DRAG_MOVES_KEY, "1")
    }
    if (saved === "pan" || saved === "orbit") store(CAMERA_MODE_KEY, "select")
  } catch {
    // Storage blocked: the defaults.
  }
}

export function readCameraMode(): CameraMode {
  if (mode == null) load()
  return mode!
}

/** Whether a left-drag moves the view; null when it was never chosen. */
export function readDragMoves(): boolean | null {
  if (dragMoves === undefined) load()
  return dragMoves!
}

const changed = () => {
  for (const l of listeners) l()
}

export function setCameraMode(next: CameraMode): void {
  readCameraMode()
  mode = next
  store(CAMERA_MODE_KEY, next)
  changed()
}

export function setDragMoves(on: boolean): void {
  readCameraMode()
  dragMoves = on
  store(DRAG_MOVES_KEY, on ? "1" : "0")
  changed()
}

/** Forget what was read (tests). */
export function resetCameraMode(): void {
  mode = null
  dragMoves = undefined
}

export function subscribeCameraMode(l: () => void) {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export function useCameraMode(): CameraMode {
  return useSyncExternalStore(
    subscribeCameraMode,
    readCameraMode,
    () => "select"
  )
}

export function useDragMoves(): boolean | null {
  return useSyncExternalStore(subscribeCameraMode, readDragMoves, () => null)
}
