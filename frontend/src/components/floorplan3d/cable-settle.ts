/**
 * Hanging cords that make way for each other (docs/architecture/racks.md →
 * Natural cables). Each cord is a chain of points with a thickness, starting
 * in the shape `placeLoops` gave it. A fixed number of steps then moves
 * them: cords nearer than their thickness go apart, a cord that moved lies
 * where it weighs least, and every cord keeps its length, its bend limit
 * and its place in front of the devices. Its ends and the first bit out of
 * each port never move.
 *
 * What is smoothed is how far a cord has moved, not the cord: so one
 * nothing touches stays exactly as it was, and one that makes way does it
 * over a stretch, without a kink. No chance and a fixed order: the same
 * cords always settle the same. A step reaches only the cords that touch,
 * so a new one moves its neighbours and not the rack.
 *
 * Plain numbers in and out, for a worker (settle-worker.ts). Metres.
 */

export interface SettleInput {
  /** Every cord's points after one another: x, y, z. */
  points: Float32Array
  /** Where each cord starts (in points), and the end of the last. */
  starts: Uint32Array
  /** Half a cord's width. */
  radius: Float32Array
  /** Its bend limit. */
  bend: Float32Array
  /** How far in and how far out it may go (z: in is more), and to a side. */
  inner: Float32Array
  outer: Float32Array
  side: Float32Array
}

const STEPS = 40
/** How often the near ones are looked for again (steps), and from how far
 * apart they count as near. */
const SEARCH_EVERY = 6
const SEARCH_M = 0.004
const CELL_M = 0.014
/** Cords lie this far apart (m). */
const GAP_M = 0.0005
/** A contact this shallow counts as parted (m). */
const SLACK_M = 0.0002
/** How much of a contact one step undoes: many touch at once. */
const PUSH = 0.6
/** How strongly a move is spread along its cord. */
const SPREAD = 0.45
/** How far a cord that made way sinks in one step (m). */
const SINK_M = 0.00004
/** Points held at each end: the first straight bit. */
const HELD = 2

/**
 * The settled points, or null when `outOfTime` says so (asked between
 * steps): the caller then keeps the shape it had.
 */
export function settle(
  input: SettleInput,
  outOfTime?: () => boolean
): Float32Array | null {
  const { points: rest, starts, radius, bend, inner, outer, side } = input
  const cords = starts.length - 1
  const n = rest.length / 3
  const p = Float64Array.from(rest)
  const move = new Float64Array(rest.length)
  const cordOf = new Uint32Array(n)
  /** 1 where a point may move. */
  const free = new Float64Array(n)
  const length = new Float64Array(n)
  for (let c = 0; c < cords; c++)
    for (let i = starts[c]; i < starts[c + 1]; i++) {
      cordOf[i] = c
      free[i] = i >= starts[c] + HELD && i < starts[c + 1] - HELD ? 1 : 0
      if (i + 1 < starts[c + 1]) length[i] = far(p, i, i + 1)
    }
  /** Cords something touched: only they move. */
  const moved = new Uint8Array(cords)
  let pairs: number[] = []
  for (let step = 0; step < STEPS; step++) {
    if (outOfTime?.()) return null
    if (step % SEARCH_EVERY === 0)
      pairs = nearPairs(p, starts, cordOf, radius, length)
    // The last steps only part them: nothing pushes them together again.
    const calm = 1 - step / (STEPS * 0.8)
    if (calm > 0)
      for (let c = 0; c < cords; c++) {
        if (!moved[c]) continue
        const [from, to] = [starts[c], starts[c + 1]]
        for (let i = from * 3; i < to * 3; i++) move[i] = p[i] - rest[i]
        for (let i = from + 1; i < to - 1; i++) {
          if (!free[i]) continue
          for (let k = 0; k < 3; k++) {
            const j = i * 3 + k
            move[j] +=
              ((move[j - 3] + move[j + 3]) / 2 - move[j]) * SPREAD * 2 * calm
          }
          move[i * 3 + 1] -= SINK_M * calm
        }
        for (let i = from * 3; i < to * 3; i++) p[i] = rest[i] + move[i]
      }
    const touched = part(p, pairs, cordOf, radius, free, moved)
    // Nothing left to part, and nothing pushes them together any more.
    if (!touched && calm <= 0) break
    for (let c = 0; c < cords; c++) {
      if (!moved[c]) continue
      keep(p, starts[c], starts[c + 1], free, length, bend[c])
      for (let i = starts[c]; i < starts[c + 1]; i++) {
        if (!free[i]) continue
        const j = i * 3
        p[j] = Math.min(side[c], Math.max(-side[c], p[j]))
        p[j + 2] = Math.min(inner[c], Math.max(outer[c], p[j + 2]))
      }
    }
  }
  return Float32Array.from(p)
}

function far(p: Float64Array, i: number, j: number): number {
  return Math.hypot(
    p[i * 3] - p[j * 3],
    p[i * 3 + 1] - p[j * 3 + 1],
    p[i * 3 + 2] - p[j * 3 + 2]
  )
}

/** A chain's pieces back to their length and its bends within the limit. */
function keep(
  p: Float64Array,
  from: number,
  to: number,
  free: Float64Array,
  length: Float64Array,
  bend: number
) {
  for (let i = from; i < to - 1; i++) {
    const w = free[i] + free[i + 1]
    if (!w) continue
    const d = far(p, i, i + 1)
    if (d < 1e-9) continue
    const f = (d - length[i]) / d / w
    for (let k = 0; k < 3; k++) {
      const v = (p[(i + 1) * 3 + k] - p[i * 3 + k]) * f
      p[i * 3 + k] += v * free[i]
      p[(i + 1) * 3 + k] -= v * free[i + 1]
    }
  }
  for (let turn = 0; turn < 3; turn++)
    for (let i = from + 1; i < to - 1; i++) {
      const w = free[i - 1] + 4 * free[i] + free[i + 1]
      if (!w) continue
      // The middle of three points on a circle of radius R lies a·b / 2R off
      // the line between the others.
      const [a, b] = [length[i - 1], length[i]]
      const t = a / (a + b)
      let off = 0
      for (let k = 0; k < 3; k++) {
        const l = p[(i - 1) * 3 + k] * (1 - t) + p[(i + 1) * 3 + k] * t
        _v[k] = l - p[i * 3 + k]
        off += _v[k] * _v[k]
      }
      off = Math.sqrt(off)
      const most = (a * b) / (2 * bend)
      if (off <= most) continue
      const f = (off - most) / off / w
      for (let k = 0; k < 3; k++) {
        p[i * 3 + k] += _v[k] * f * 2 * free[i]
        p[(i - 1) * 3 + k] -= _v[k] * f * free[i - 1]
        p[(i + 1) * 3 + k] -= _v[k] * f * free[i + 1]
      }
    }
}
const _v = [0, 0, 0]

/** The pieces of different cords near each other: the first points of both,
 * after one another. */
function nearPairs(
  p: Float64Array,
  starts: Uint32Array,
  cordOf: Uint32Array,
  radius: Float32Array,
  length: Float64Array
): number[] {
  const cells = new Map<number, number[]>()
  const out: number[] = []
  const seen = new Int32Array(cordOf.length).fill(-1)
  const at = (v: number) => Math.floor(v / CELL_M) + 512
  for (let c = 0; c + 1 < starts.length; c++) {
    const own: [number, number][] = []
    for (let i = starts[c]; i + 1 < starts[c + 1]; i++) {
      const reach = radius[c] + SEARCH_M
      const lo = [0, 0, 0]
      const hi = [0, 0, 0]
      for (let k = 0; k < 3; k++) {
        const [a, b] = [p[i * 3 + k], p[i * 3 + 3 + k]]
        lo[k] = at(Math.min(a, b) - reach)
        hi[k] = at(Math.max(a, b) + reach)
      }
      for (let x = lo[0]; x <= hi[0]; x++)
        for (let y = lo[1]; y <= hi[1]; y++)
          for (let z = lo[2]; z <= hi[2]; z++) {
            const key = (x * 1024 + y) * 1024 + z
            const cell = cells.get(key)
            if (cell)
              for (const j of cell) {
                if (seen[j] === i) continue
                seen[j] = i
                const most =
                  (length[i] + length[j]) / 2 +
                  radius[c] +
                  radius[cordOf[j]] +
                  SEARCH_M
                let d = 0
                for (let k = 0; k < 3; k++)
                  d +=
                    ((p[i * 3 + k] +
                      p[i * 3 + 3 + k] -
                      p[j * 3 + k] -
                      p[j * 3 + 3 + k]) /
                      2) **
                    2
                if (d < most * most) out.push(j, i)
              }
            own.push([key, i])
          }
    }
    for (const [key, i] of own) {
      const cell = cells.get(key)
      if (cell) cell.push(i)
      else cells.set(key, [i])
    }
  }
  return out
}

/** Where two pieces are nearest: how far along each, and how far apart. */
const near = { s: 0, t: 0, d: 0, x: 0, y: 0, z: 0 }
export function nearest(
  p: ArrayLike<number>,
  i: number,
  j: number
): typeof near {
  const [a, b] = [i * 3, j * 3]
  const ux = p[a + 3] - p[a]
  const uy = p[a + 4] - p[a + 1]
  const uz = p[a + 5] - p[a + 2]
  const vx = p[b + 3] - p[b]
  const vy = p[b + 4] - p[b + 1]
  const vz = p[b + 5] - p[b + 2]
  const wx = p[a] - p[b]
  const wy = p[a + 1] - p[b + 1]
  const wz = p[a + 2] - p[b + 2]
  const uu = ux * ux + uy * uy + uz * uz
  const vv = vx * vx + vy * vy + vz * vz
  const uv = ux * vx + uy * vy + uz * vz
  const uw = ux * wx + uy * wy + uz * wz
  const vw = vx * wx + vy * wy + vz * wz
  const det = uu * vv - uv * uv
  let s = det > 1e-6 * uu * vv ? clamp01((uv * vw - vv * uw) / det) : 0.5
  const t = vv > 0 ? clamp01((uv * s + vw) / vv) : 0
  s = uu > 0 ? clamp01((uv * t - uw) / uu) : 0
  near.s = s
  near.t = t
  near.x = wx + ux * s - vx * t
  near.y = wy + uy * s - vy * t
  near.z = wz + uz * s - vz * t
  near.d = Math.sqrt(near.x * near.x + near.y * near.y + near.z * near.z)
  return near
}
function clamp01(v: number): number {
  return v < 0 ? 0 : v > 1 ? 1 : v
}

/** Pieces closer than their cords are thick go apart. */
function part(
  p: Float64Array,
  pairs: readonly number[],
  cordOf: Uint32Array,
  radius: Float32Array,
  free: Float64Array,
  moved: Uint8Array
): boolean {
  let touched = false
  for (let q = 0; q < pairs.length; q += 2) {
    const [i, j] = [pairs[q], pairs[q + 1]]
    const [a, b] = [cordOf[i], cordOf[j]]
    const wide = radius[a] + radius[b] + GAP_M
    const c = nearest(p, i, j)
    // One nothing has touched yet moves only when it is really in the way.
    if (c.d >= (moved[a] || moved[b] ? wide : wide - GAP_M)) continue
    let { x, y, z } = c
    if (c.d < 1e-6) {
      // One in the other: the later cord goes out.
      ;[x, y, z] = [0, 0, 1]
    } else {
      x /= c.d
      y /= c.d
      z /= c.d
    }
    const wi = (1 - c.s) * free[i]
    const wi1 = c.s * free[i + 1]
    const wj = (1 - c.t) * free[j]
    const wj1 = c.t * free[j + 1]
    const w = wi * (1 - c.s) + wi1 * c.s + wj * (1 - c.t) + wj1 * c.t
    if (w < 1e-6) continue
    // Near a held end little can move: never far in one step.
    const f = Math.min(wide, ((wide - c.d) * PUSH) / Math.max(w, 0.3))
    moved[a] = moved[b] = 1
    if (wide - c.d > SLACK_M) touched = true
    push(p, i, x, y, z, f * wi)
    push(p, i + 1, x, y, z, f * wi1)
    push(p, j, x, y, z, -f * wj)
    push(p, j + 1, x, y, z, -f * wj1)
  }
  return touched
}

function push(
  p: Float64Array,
  i: number,
  x: number,
  y: number,
  z: number,
  f: number
) {
  p[i * 3] += x * f
  p[i * 3 + 1] += y * f
  p[i * 3 + 2] += z * f
}
