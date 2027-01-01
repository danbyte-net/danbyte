import { bundleSpots } from "@/components/floorplan/tray-lanes"

/**
 * The bundles of a tray with lanes, along its way. A bundle's places come
 * from everything that lies in it; where cables have left, those that stay
 * lie close together again. No drawing code, and no memory.
 */

/** Ends this near each other (m) are one place where cables leave or join:
 * between them the bundle stays as it is. */
const ONE_PLACE_M = 0.4
/** How far past the last of them the others close up (m). */
const AFTER_M = 0.15
/** Air between two cables, and round a bundle (m). */
const AIR_M = 0.00025
const STRAP_M = 0.0004

/** From the left side and up from the floor (m). */
export type Spot = readonly [number, number]

/** A cable on a stretch of the tray, along its line (m). */
export interface Rider {
  id: string
  /** Its radius. */
  r: number
  lo: number
  hi: number
}

/** The places from here on, until the next one. */
export interface Stretch {
  from: number
  places: ReadonlyMap<string, Spot>
}

/** A bundle as the server has it: its middle and its radius. */
export type Ring = readonly [number, number, number]

/** The places of `on`, close together where the bundle lies: each cable
 * takes the free place nearest the one it had. */
function pack(
  on: readonly Rider[],
  [x, y, radius]: Ring,
  before: ReadonlyMap<string, Spot>
): Map<string, Spot> {
  const pitch = 2 * Math.max(...on.map((c) => c.r)) + AIR_M
  const low = Math.max(...on.map((c) => c.r)) + STRAP_M
  const spots = bundleSpots(on.length).map(([across, up]) => [
    (across * pitch) / 2,
    (up * pitch * Math.sqrt(3)) / 2,
  ])
  // About the middle, and down on what the bundle lies on.
  const xs = spots.map((s) => s[0])
  const mid = (Math.min(...xs) + Math.max(...xs)) / 2
  const down = Math.min(...spots.map((s) => s[1]))
  const at = spots.map(([a, b]): Spot => [
    x + a - mid,
    y - radius + low + b - down,
  ])
  const pairs = on.flatMap(({ id }) => {
    const p = before.get(id) as Spot
    return at.map((s, i) => ({
      id,
      i,
      far: Math.round(Math.hypot(s[0] - p[0], s[1] - p[1]) * 1e6),
    }))
  })
  pairs.sort((a, b) => a.far - b.far || (a.id < b.id ? -1 : 1) || a.i - b.i)
  const out = new Map<string, Spot>()
  const taken = new Set<number>()
  for (const { id, i } of pairs) {
    if (out.has(id) || taken.has(i)) continue
    out.set(id, at[i])
    taken.add(i)
  }
  return out
}

/** One bundle's places along a tray `length` long. */
export function tighten(
  ring: Ring,
  riders: readonly Rider[],
  given: ReadonlyMap<string, Spot>,
  length: number
): Stretch[] {
  const mine = riders.filter((c) => given.has(c.id) && c.hi > c.lo)
  const all = new Set(mine.map((c) => c.id)).size
  const ends = mine
    .flatMap((c) => [c.lo, c.hi])
    .filter((s) => s > 0.05 && s < length - 0.05)
    .sort((a, b) => a - b)
  const marks: [number, number][] = []
  for (const s of ends) {
    const last = marks.at(-1)
    if (last && s - last[1] < ONE_PLACE_M) last[1] = s
    else marks.push([s, s])
  }
  // By turns what passes between two marks, and everything at a mark.
  const parts: { from: number; lo: number; hi: number }[] = []
  let at = -Infinity
  let free = 0
  marks.forEach(([lo, hi], i) => {
    const next = i + 1 < marks.length ? marks[i + 1][0] : length
    const before = Math.min(AFTER_M, (lo - free) / 4)
    const after = Math.min(AFTER_M, (next - hi) / 4)
    parts.push({ from: at, lo: free, hi: lo })
    parts.push({ from: lo - before, lo, hi })
    at = hi + after
    free = hi
  })
  parts.push({ from: at, lo: free, hi: length })

  const out: Stretch[] = []
  let now: ReadonlyMap<string, Spot> = given
  let who = ""
  parts.forEach(({ from, lo, hi }, i) => {
    const mark = i % 2 === 1
    const mid = (lo + hi) / 2
    const on = new Map<string, Rider>()
    for (const c of mine)
      if (mark ? c.lo <= hi && c.hi >= lo : c.lo <= mid && c.hi >= mid)
        on.set(c.id, c)
    const list = [...on.values()].sort((a, b) => (a.id < b.id ? -1 : 1))
    const names = list.map((c) => c.id).join("|")
    if (!list.length || names === who) return
    who = names
    const wish = new Map(
      list.map((c) => [c.id, now.get(c.id) ?? (given.get(c.id) as Spot)])
    )
    now = list.length === all ? given : pack(list, ring, wish)
    out.push({ from: out.length ? from : -Infinity, places: now })
  })
  return out
}

/** The stretch a point of the tray is in. */
export function stretchAt(
  stretches: readonly Stretch[],
  s: number
): Stretch | undefined {
  let on: Stretch | undefined
  for (const x of stretches) if (x.from <= s) on = x
  return on
}
