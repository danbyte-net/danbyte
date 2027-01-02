import type { Solid } from "./solids"

/**
 * Walking through a room: where a step ends, what one can stand under, and
 * where one starts. Works on the plan's boxes (solids.ts) alone, so a hall
 * of racks costs a few multiplications a frame.
 */

/** Half the width of the one walking (m): fits through any door. */
export const BODY_RADIUS = 0.22
/** Lower things are stepped over: a threshold, a cable on the floor (m). */
const STEP_OVER = 0.25
/** What is above the eyes (m). */
const HEAD = 0.1

export const EYE_STANDING = 1.7
export const EYE_CROUCHED = 0.9
const EYE_LOWEST = 0.3
const EYE_HIGHEST = 3
const EYE_STEP = 0.3

export const WALK_SPEED = 1.4
export const RUN_SPEED = 4
export const CROUCH_SPEED = 0.7

export const ZOOM_MAX = 6

/** Longest stretch taken in one go, less than a wall is thick (m). */
const SUB_STEP = 0.08
/** Closer than this counts as beside it, not in it (m). */
const TOUCH = 1e-3

export type Spot = readonly [x: number, z: number]

/** How high the body reaches with the eyes at `eye`. On a ladder - higher
 * than standing - it is no taller than when standing. */
const bodyTop = (eye: number) => Math.min(eye, EYE_STANDING) + HEAD

/** The way out of a box the body overlaps, or null when it doesn't. */
function wayOut([x, z]: Spot, s: Solid): Spot | null {
  const dx = x - s.x
  const dz = z - s.z
  const a = dx * s.ux + dz * s.uz
  const b = -dx * s.uz + dz * s.ux
  const na = Math.max(-s.hu, Math.min(s.hu, a))
  const nb = Math.max(-s.hv, Math.min(s.hv, b))
  let oa = a - na
  let ob = b - nb
  const off = Math.hypot(oa, ob)
  if (off >= BODY_RADIUS - TOUCH) return null
  if (off > 1e-9) {
    const k = (BODY_RADIUS - off) / off
    oa *= k
    ob *= k
  } else if (s.hu - Math.abs(a) < s.hv - Math.abs(b)) {
    // Its middle is in the box: out through the nearest side.
    oa = (a < 0 ? -1 : 1) * (s.hu - Math.abs(a) + BODY_RADIUS)
    ob = 0
  } else {
    oa = 0
    ob = (b < 0 ? -1 : 1) * (s.hv - Math.abs(b) + BODY_RADIUS)
  }
  return [oa * s.ux - ob * s.uz, oa * s.uz + ob * s.ux]
}

const inTheWay = (s: Solid, top: number) => s.y1 > STEP_OVER && s.y0 < top

/** What the body stands in, with the eyes at `eye`. */
function standsIn(p: Spot, eye: number, solids: readonly Solid[]): Solid[] {
  const top = bodyTop(eye)
  return solids.filter((s) => inTheWay(s, top) && wayOut(p, s) !== null)
}

/**
 * Where a step from `p` by (dx, dz) ends: along whatever is met, never into
 * it. What the body already stands in does not hold it, so there is always
 * a way out.
 */
export function walkStep(
  p: Spot,
  dx: number,
  dz: number,
  eye: number,
  solids: readonly Solid[]
): Spot {
  const len = Math.hypot(dx, dz)
  if (len === 0) return p
  const top = bodyTop(eye)
  const reach = len + BODY_RADIUS
  const near = solids.filter(
    (s) =>
      inTheWay(s, top) &&
      Math.hypot(s.x - p[0], s.z - p[1]) < Math.hypot(s.hu, s.hv) + reach &&
      wayOut(p, s) === null
  )
  const steps = Math.ceil(len / SUB_STEP)
  let at = p
  for (let i = 0; i < steps; i++) {
    let next: Spot = [at[0] + dx / steps, at[1] + dz / steps]
    let clear = false
    for (let k = 0; k < 4 && !clear; k++) {
      clear = true
      for (const s of near) {
        const out = wayOut(next, s)
        if (!out) continue
        next = [next[0] + out[0], next[1] + out[1]]
        clear = false
      }
    }
    // A corner too tight for the body: it stops there.
    if (!clear && near.some((s) => wayOut(next, s) !== null)) return at
    at = next
  }
  return at
}

/** The nearest spot to `p` where one can stand, first towards `from`. */
export function freeSpot(p: Spot, from: Spot, solids: readonly Solid[]): Spot {
  const free = (q: Spot) => standsIn(q, EYE_STANDING, solids).length === 0
  if (free(p)) return p
  const towards = Math.atan2(from[1] - p[1], from[0] - p[0])
  for (let r = 0.2; r <= 4; r += 0.2)
    for (let i = 0; i <= 12; i++)
      for (const side of i === 0 || i === 12 ? [1] : [1, -1]) {
        const a = towards + (side * i * Math.PI) / 12
        const q: Spot = [p[0] + Math.cos(a) * r, p[1] + Math.sin(a) * r]
        if (free(q)) return q
      }
  return p
}

/**
 * Where walking starts from the middle of the view, and the spot it faces.
 * Seen from outside, the middle of a room with walls all round is the outside
 * of the nearest one. Then it starts on that wall's other side, where `home`
 * is. Null: what is in the middle of the view is no wall.
 */
export function insideSpot(
  p: Spot,
  home: Spot,
  solids: readonly Solid[],
  walls: readonly Solid[]
): { at: Spot; facing: Spot } | null {
  if (standsIn(p, EYE_STANDING, walls).length === 0) return null
  return { at: freeSpot(p, home, solids), facing: home }
}

/** Whether one can come up here from `eye` to `to` without hitting
 * something overhead. */
export function canRise(
  p: Spot,
  eye: number,
  to: number,
  solids: readonly Solid[]
): boolean {
  const now = standsIn(p, eye, solids)
  return standsIn(p, to, solids).every((s) => now.includes(s))
}

/** The eye height a Page Up or Page Down away. */
export function eyeStep(eye: number, up: boolean): number {
  const next = eye + (up ? EYE_STEP : -EYE_STEP)
  return Math.min(EYE_HIGHEST, Math.max(EYE_LOWEST, Math.round(next * 10) / 10))
}

/** The zoom after a turn of the wheel of `px` (down is out). */
export function zoomBy(zoom: number, px: number): number {
  const next = zoom * Math.exp(-Math.max(-240, Math.min(240, px)) * 0.0018)
  return next < 1.02 ? 1 : Math.min(ZOOM_MAX, next)
}

/** The lens (vertical angle, degrees) that magnifies `base` so much. */
export function zoomedFov(base: number, zoom: number): number {
  return (Math.atan(Math.tan((base * Math.PI) / 360) / zoom) * 360) / Math.PI
}

/** Where to on the floor (unit or zero), for the keys held (`e.code`) and
 * the way one looks. */
export function walkDirection(keys: ReadonlySet<string>, yaw: number): Spot {
  const on = (...codes: string[]) => (codes.some((c) => keys.has(c)) ? 1 : 0)
  const ahead = on("KeyW", "ArrowUp") - on("KeyS", "ArrowDown")
  const right = on("KeyD", "ArrowRight") - on("KeyA", "ArrowLeft")
  const n = Math.hypot(ahead, right)
  if (n === 0) return [0, 0]
  const s = Math.sin(yaw)
  const c = Math.cos(yaw)
  return [(-s * ahead + c * right) / n, (-c * ahead - s * right) / n]
}
