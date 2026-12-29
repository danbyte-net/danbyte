import * as THREE from "three"

import type { DrawnLoop } from "./cable-loops"

/**
 * Which cord is under the pointer (docs/architecture/racks.md → Natural
 * cables), as a pure choice:
 *
 * - the cord whose surface the ray meets first; how deep its middle lies
 *   does not count, or a cord the ray only grazes beats the one in front;
 * - with none under it, the nearest within a few pixels, so a thin cord
 *   can be hit;
 * - the cord that has the pointer keeps it until the pointer is clearly on
 *   another one, or clearly off it. So a pointer that stands still never
 *   changes its cord.
 */

/** How near the pointer may be to a cord it is not on (px). */
export const NEAR_PX = 4
/** How much further it may go before a cord lets go of it (px). */
const LEAVE_PX = 3
/** How far onto another cord it must be to change (px), but never more than
 * this share of that cord's own half width. */
const CHANGE_PX = 1.5
const CHANGE_SHARE = 0.4

export interface CordPick {
  index: number
  /** Along the ray (m). */
  distance: number
  /** The ray meets the cord itself; false: it only passes near it. */
  direct: boolean
}

const _hit = new THREE.Vector3()
const _onRay = new THREE.Vector3()
const _onCord = new THREE.Vector3()
const _a = new THREE.Vector3()
const _b = new THREE.Vector3()
const _box = new THREE.Box3()

export function pickCord(
  tubes: readonly Pick<DrawnLoop, "points" | "radius">[],
  boxes: readonly THREE.Box3[],
  ray: THREE.Ray,
  /** A pixel's size at one metre from the eye (m). */
  pixel: number,
  /** The cord that has the pointer now. */
  held: number | null = null
): CordPick | null {
  let on: (CordPick & { inside: number }) | null = null
  let near: (CordPick & { gap: number }) | null = null
  let kept: CordPick | null = null
  for (let n = 0; n < tubes.length; n++) {
    const reach = (n === held ? NEAR_PX + LEAVE_PX : NEAR_PX) * pixel
    const eye = boxes[n].distanceToPoint(ray.origin)
    const size = boxes[n].getSize(_a).length()
    _box.copy(boxes[n]).expandByScalar(reach * (eye + size))
    if (!ray.intersectBox(_box, _hit)) continue
    const { points, radius } = tubes[n]
    let entry = Infinity
    let inside = 0
    let gap = Infinity
    let at = 0
    for (let i = 1; i < points.length; i++) {
      _a.fromArray(points[i - 1])
      _b.fromArray(points[i])
      // Rounding may take the square just below 0.
      const d = Math.sqrt(
        Math.max(0, ray.distanceSqToSegment(_a, _b, _onRay, _onCord))
      )
      const along = _onRay.distanceTo(ray.origin)
      const px = pixel * Math.max(along, 1e-6)
      if (d <= radius) {
        // Where the ray enters the cord, not where it passes its middle.
        const t = _b.sub(_a).normalize().dot(ray.direction)
        const slant = Math.max(0.2, Math.sqrt(1 - t * t))
        const e = along - Math.sqrt(radius * radius - d * d) / slant
        if (e < entry) entry = e
        inside = Math.max(inside, (radius - d) / px)
      } else if ((d - radius) / px < gap) {
        gap = (d - radius) / px
        at = along
      }
    }
    if (entry < Infinity) {
      const least = Math.min(
        CHANGE_PX,
        (CHANGE_SHARE * radius) / (pixel * Math.max(entry, 1e-6))
      )
      const hit = { index: n, distance: entry, direct: true }
      if (n === held) kept = hit
      if (!on || entry < on.distance) on = { ...hit, inside: inside - least }
    } else {
      const hit = { index: n, distance: at, direct: false }
      if (n === held && gap <= NEAR_PX + LEAVE_PX) kept = hit
      if (gap <= NEAR_PX && (!near || gap < near.gap)) near = { ...hit, gap }
    }
  }
  if (kept && !(on && on.index !== held && on.inside >= 0)) return kept
  const got = on ?? near
  return got && { index: got.index, distance: got.distance, direct: got.direct }
}
