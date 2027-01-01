import type { Pt } from "./shapes"

/** What of a run is in view: how far in, and the point in the middle
 * (cells). */
export interface RunView {
  zoom: number
  middle: Pt
}

export interface RunBox {
  x: number
  y: number
  w: number
  h: number
}

/** Room round the run (px). */
const PAD = 14
/** A short run is not blown up past this (px per cell). */
const MOST = 22
/** As close as one can get (px per cell). */
const CLOSEST = 66
/** One press of a zoom button. */
export const ZOOM_STEP = 1.6

export function runBox(trays: readonly { points: readonly Pt[] }[]): RunBox {
  const all = trays.flatMap((t) => t.points)
  const xs = all.map((p) => p[0])
  const ys = all.map((p) => p[1])
  const [x, y] = [Math.min(...xs), Math.min(...ys)]
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y }
}

/** How high the map is: what the run needs at the width it has. */
export function runHeight(box: RunBox, width: number, most: number): number {
  const scale = Math.min(MOST, (width - 2 * PAD) / Math.max(box.w, 1e-6))
  return Math.round(
    Math.min(most, Math.max(Math.min(104, most), box.h * scale + 2 * PAD))
  )
}

/** The scale (px per cell) at which all of it is in view. */
export const fitScale = (box: RunBox, width: number, height: number) =>
  Math.min(
    MOST,
    Math.max(1, width - 2 * PAD) / Math.max(box.w, 1e-6),
    Math.max(1, height - 2 * PAD) / Math.max(box.h, 1e-6)
  )

export const whole = (box: RunBox): RunView => ({
  zoom: 1,
  middle: [box.x + box.w / 2, box.y + box.h / 2],
})

/** Inside the limits: never further out than all of it, the middle on the
 * run, and all of it in the middle again when it is all in view. */
export function within(view: RunView, box: RunBox, fit: number): RunView {
  const zoom = Math.max(1, Math.min(CLOSEST / fit, view.zoom))
  if (zoom <= 1.001) return whole(box)
  const hold = (v: number, from: number, size: number) =>
    Math.max(from, Math.min(from + size, v))
  return {
    zoom,
    middle: [
      hold(view.middle[0], box.x, box.w),
      hold(view.middle[1], box.y, box.h),
    ],
  }
}

/** Zoomed `by`, with the point `off` from the middle (px) staying put. */
export function zoomed(
  view: RunView,
  by: number,
  box: RunBox,
  fit: number,
  off: Pt = [0, 0]
): RunView {
  const zoom = Math.max(1, Math.min(CLOSEST / fit, view.zoom * by))
  const shift = 1 / (fit * view.zoom) - 1 / (fit * zoom)
  return within(
    {
      zoom,
      middle: [
        view.middle[0] + off[0] * shift,
        view.middle[1] + off[1] * shift,
      ],
    },
    box,
    fit
  )
}

/** As far in as it goes. */
export const closest = (view: RunView, fit: number) =>
  view.zoom >= CLOSEST / fit - 1e-6
