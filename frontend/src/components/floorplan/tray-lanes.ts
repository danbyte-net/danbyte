/**
 * Where each cable lies in a cable tray that has lanes: seen from the tray's
 * end, in millimetres from its left side and up from its floor.
 *
 * The twin of `api/tray_lay.py`, which answers the API and the 3D room; the
 * editor uses this one while lanes are dragged. Both are tested with the
 * same cases (`tray-lanes.cases.json`). No drawing code, no memory: the same
 * input always gives the same places.
 */

export type LaneKind = "power" | "copper" | "fiber" | "others"
export type LaneLay = "side" | "round" | "loose"

export interface LaneBundle {
  id: string
  name: string
  /** Filled up with cables that nobody placed by hand. */
  fill?: boolean
}

export interface Lane {
  id: string
  name: string
  /** On the trays that don't say it themselves; null: an equal share. */
  width_mm: number | null
  takes: LaneKind[]
  tag?: string | null
  lay: LaneLay
  bundle_size: number
  divider?: boolean
  /** Only on the trays that list it. */
  optional?: boolean
  bundles: LaneBundle[]
}

export interface TrayLaneWidth {
  id: string
  width_mm: number | null
}

export interface LaneCable {
  id: string
  kind: "power" | "copper" | "fiber"
  diameter_mm: number
  tags?: readonly string[]
}

export interface LaneTray {
  id: string
  /** The lanes it has, where that is not all of the run's. */
  lanes: TrayLaneWidth[]
  cables: readonly string[]
}

export interface Placed {
  cable: string
  /** null: along the whole run. */
  tray: string | null
  /** null: by itself. */
  lane: string | null
  bundle: string | null
}

export interface HeldBundle {
  number: number
  id: string | null
  name: string
  cables: string[]
}

export type Held = Record<string, Record<string, HeldBundle[]>>

const GAP_MM = 0.25
const STRAP_MM = 0.4
const APART_MM = 2
export const MIN_LANE_MM = 20
const TRIES = 14

// ── which lane, which bundle ─────────────────────────────────────────────

/** The run's lanes one tray has, each with its width there. */
export function lanesOn(
  lanes: readonly Lane[],
  listed: readonly TrayLaneWidth[] | null | undefined
): Lane[] {
  if (!listed?.length) return lanes.filter((x) => !x.optional)
  const own = new Map(listed.map((x) => [x.id, x.width_mm]))
  return lanes
    .filter((x) => own.has(x.id))
    .map((x) => ({ ...x, width_mm: own.get(x.id) ?? null }))
}

/** The lane a cable goes into by itself. */
export function laneFor(
  cable: LaneCable,
  lanes: readonly Lane[]
): Lane | undefined {
  return (
    lanes.find((l) => l.tag && cable.tags?.includes(l.tag)) ??
    lanes.find((l) => l.takes.includes(cable.kind)) ??
    lanes.find((l) => l.takes.includes("others")) ??
    lanes.at(-1)
  )
}

/** A lane's bundles: the kept ones, filled up where they are to be, then
 * new ones. `hand`: who was put in which. */
export function bundleUp(
  lane: Lane,
  cables: readonly string[],
  hand: ReadonlyMap<string, string>
): HeldBundle[] {
  const size = lane.bundle_size || 24
  const out: HeldBundle[] = lane.bundles.map((b, i) => ({
    number: i + 1,
    id: b.id,
    name: b.name,
    cables: [],
  }))
  const byId = new Map(out.map((b) => [b.id, b]))
  let rest: string[] = []
  for (const c of cables) {
    const b = byId.get(hand.get(c) ?? "")
    if (b) b.cables.push(c)
    else rest.push(c)
  }
  lane.bundles.forEach((b, i) => {
    if (!b.fill) return
    const room = Math.max(0, size - out[i].cables.length)
    out[i].cables.push(...rest.slice(0, room))
    rest = rest.slice(room)
  })
  for (let at = 0; at < rest.length; at += size)
    out.push({
      number: out.length + 1,
      id: null,
      name: "",
      cables: rest.slice(at, at + size),
    })
  return out
}

/** Every tray's lanes with their bundles. A lane that doesn't bundle has one
 * entry with all its cables. */
export function arrange(
  lanes: readonly Lane[],
  trays: readonly LaneTray[],
  cables: readonly LaneCable[],
  placed: readonly Placed[]
): Held {
  const whole = new Map(
    placed.filter((p) => !p.tray).map((p) => [p.cable, p] as const)
  )
  const here = new Map(
    placed
      .filter((p) => p.tray)
      .map((p) => [`${p.tray} ${p.cable}`, p] as const)
  )
  const order = new Map(cables.map((c, i) => [c.id, i] as const))
  const inOrder = (ids: Iterable<string>) =>
    [...ids].sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0))
  const byId = new Map(cables.map((c) => [c.id, c] as const))
  const bundles = new Map(
    lanes.map((l) => [l.id, new Set(l.bundles.map((b) => b.id))] as const)
  )

  const members = new Map(lanes.map((l) => [l.id, new Set<string>()] as const))
  const put = trays.map((tray) => {
    const there = lanesOn(lanes, tray.lanes)
    const rows = new Map(
      there.map((l) => [l.id, [] as [string, string | null][]] as const)
    )
    if (there.length)
      for (const c of inOrder(tray.cables.filter((id) => order.has(id)))) {
        const own = here.get(`${tray.id} ${c}`)
        const hand = own ?? whole.get(c)
        const byHand = hand?.lane && rows.has(hand.lane) ? hand.lane : null
        const lane =
          byHand ?? (laneFor(byId.get(c) as LaneCable, there) as Lane).id
        const only =
          byHand && own?.bundle && bundles.get(lane)?.has(own.bundle)
            ? own.bundle
            : null
        rows.get(lane)?.push([c, only])
        members.get(lane)?.add(c)
      }
    return { tray: tray.id, rows }
  })

  const made = new Map<string, HeldBundle[]>()
  for (const lane of lanes)
    if (lane.lay === "round") {
      const hand = new Map<string, string>()
      for (const [c, p] of whole)
        if (p.lane === lane.id && p.bundle) hand.set(c, p.bundle)
      made.set(
        lane.id,
        bundleUp(lane, inOrder(members.get(lane.id) ?? []), hand)
      )
    }

  const out: Held = {}
  for (const { tray, rows } of put) {
    out[tray] = {}
    for (const [lane, got] of rows) {
      const all = made.get(lane)
      if (!all) {
        out[tray][lane] = got.length
          ? [{ number: 0, id: null, name: "", cables: got.map(([c]) => c) }]
          : []
        continue
      }
      const own = got.filter(([, b]) => b)
      const moved = new Set(own.map(([c]) => c))
      const on = new Set(got.map(([c]) => c))
      out[tray][lane] = all
        .map((b) => ({
          ...b,
          cables: [
            ...b.cables.filter((c) => on.has(c) && !moved.has(c)),
            ...own.filter(([, only]) => only === b.id).map(([c]) => c),
          ],
        }))
        .filter((b) => b.cables.length)
    }
  }
  return out
}

// ── the places ───────────────────────────────────────────────────────────

const sum = (xs: Iterable<number>) => {
  let n = 0
  for (const x of xs) n += x
  return n
}

/** Each lane's width on a tray `total` wide: as given when that adds up,
 * else in proportion, but not under what its cables need. */
export function laneWidths(
  total: number,
  lanes: readonly { width_mm: number | null }[],
  needs: readonly number[]
): number[] {
  if (!lanes.length) return []
  const given = lanes.map((l) => l.width_mm)
  const known = given.filter((w): w is number => !!w)
  let share: number[]
  if (!known.length) share = given.map(() => 1)
  else {
    let each = 0
    if (known.length < given.length) {
      each = (total - sum(known)) / (given.length - known.length)
      if (each < MIN_LANE_MM) each = sum(known) / known.length
    }
    share = given.map((w) => w || each)
    if (known.length === given.length && Math.abs(sum(share) - total) < 0.5)
      return share
  }
  const held = new Map<number, number>()
  for (;;) {
    const left = total - sum(held.values())
    const parts = sum(share.filter((_, i) => !held.has(i)))
    const out = share.map((s, i) => held.get(i) ?? (s * left) / parts)
    const short = out.flatMap((w, i) =>
      !held.has(i) && w < needs[i] - 1e-9 ? [i] : []
    )
    if (
      !short.length ||
      sum([...held.keys(), ...short].map((i) => needs[i])) >= total ||
      held.size + short.length === share.length
    )
      return out
    for (const i of short) held.set(i, needs[i])
  }
}

/** The nearest places of a round cluster: across in half steps, up. */
function ring(count: number): [number, number, number][] {
  let k = 0
  while (3 * k * (k + 1) + 1 < count) k++
  k = Math.floor((k * 116) / 100) + 1
  const spots: [number, number, number][] = []
  for (let a = -k; a <= k; a++)
    for (let b = -k; b <= k; b++)
      spots.push([a * a + a * b + b * b, 2 * a + b, b])
  spots.sort((p, q) => p[0] - q[0] || p[1] - q[1] || p[2] - q[2])
  return spots.slice(0, count)
}

/** The places of a bundle of `count`, nearest the middle first: across in half
 * steps, and up in rows. */
export function bundleSpots(count: number): [number, number][] {
  return ring(count).map(([, across, up]) => [across, up])
}

/** How big a bundle of these is, its strap included. */
export function ringRadius(diameters: readonly number[]): number {
  if (!diameters.length) return 0
  const big = Math.max(...diameters)
  const far = ring(diameters.length)[diameters.length - 1][0]
  return Math.sqrt(far) * (big + GAP_MM) + big / 2 + STRAP_MM
}

function seedOf(text: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++)
    h = Math.imul(h ^ text.charCodeAt(i), 0x01000193) >>> 0
  return (h % 2147483646) + 1
}

export interface LaidCable {
  id: string
  x: number
  y: number
  r: number
}

type Sized = readonly [string, number]

/** One lane's cables, from its left side and floor. */
export function placeLane(
  width: number,
  lay: LaneLay,
  groups: readonly (readonly Sized[])[]
): {
  cables: LaidCable[]
  rings: { group: number; x: number; y: number; r: number }[]
} {
  const put: LaidCable[] = []
  const rings: { group: number; x: number; y: number; r: number }[] = []
  if (lay === "round") {
    let [at, base, row] = [0, 0, 0]
    groups.forEach((group, n) => {
      if (!group.length) return
      const sizes = group.map(([, d]) => d)
      const pitch = Math.max(...sizes) + GAP_MM
      const r = ringRadius(sizes)
      if (at + 2 * r > width && at > 0) [at, base, row] = [0, base + row, 0]
      const spots = ring(group.length)
      group.forEach(([id, d], i) =>
        put.push({
          id,
          x: at + r + (spots[i][1] * pitch) / 2,
          y: base + r + (spots[i][2] * pitch * Math.sqrt(3)) / 2,
          r: d / 2,
        })
      )
      rings.push({ group: n, x: at + r, y: base + r, r })
      at += 2 * r + APART_MM
      row = Math.max(row, 2 * r)
    })
    return { cables: put, rings }
  }
  const cables = groups.flat()
  if (lay === "loose") {
    const step = cables.length ? Math.max(...cables.map(([, d]) => d)) : 1
    const columns = new Map<number, LaidCable[]>()
    for (const [id, d] of cables) {
      const r = d / 2
      let seed = seedOf(id)
      let best: LaidCable | null = null
      for (let i = 0; i < TRIES; i++) {
        seed = (seed * 16807) % 2147483647
        const x = r + (seed / 2147483647) * Math.max(0, width - d)
        let y = r
        const col = Math.floor(x / step)
        for (let k = col - 1; k <= col + 1; k++)
          for (const p of columns.get(k) ?? []) {
            const dx = Math.abs(p.x - x)
            const s = p.r + r
            if (dx < s - 0.001)
              y = Math.max(y, p.y + Math.sqrt(s * s - dx * dx))
          }
        if (!best || y < best.y) best = { id, x, y, r }
      }
      const p = best as LaidCable
      put.push(p)
      const col = Math.floor(p.x / step)
      const list = columns.get(col)
      if (list) list.push(p)
      else columns.set(col, [p])
    }
    return { cables: put, rings }
  }
  let [x, base, top] = [0, 0, 0]
  for (const [id, d] of cables) {
    if (x + d > width && x > 0) [x, base] = [0, top]
    put.push({ id, x: x + d / 2, y: base + d / 2, r: d / 2 })
    x += d + GAP_MM
    top = Math.max(top, base + d + GAP_MM)
  }
  return { cables: put, rings }
}

export interface LaidLane {
  lane: string
  x: number
  width: number
  /** Percent of its area. */
  full: number
  high: number
  tooFull: boolean
  cables: LaidCable[]
  rings: {
    number: number
    id: string | null
    name: string
    x: number
    y: number
    r: number
  }[]
}

/** A tray from its end. */
export function layTray(
  width: number,
  height: number,
  lanes: readonly Lane[],
  held: Record<string, HeldBundle[]>,
  cables: ReadonlyMap<string, LaneCable>
): LaidLane[] {
  const groups = lanes.map((l) =>
    (held[l.id] ?? []).map((b) =>
      b.cables.map((c): Sized => [c, cables.get(c)?.diameter_mm ?? 0])
    )
  )
  const needs = lanes.map((l, i) =>
    Math.max(
      0,
      ...(l.lay === "round"
        ? groups[i].map((g) => 2 * ringRadius(g.map(([, d]) => d)))
        : groups[i].flat().map(([, d]) => d))
    )
  )
  const wide = laneWidths(width, lanes, needs)
  let left = 0
  return lanes.map((l, i) => {
    const w = wide[i]
    const { cables: put, rings } = placeLane(w, l.lay, groups[i])
    const area = sum(put.map((p) => Math.PI * p.r * p.r))
    const high = put.reduce((m, p) => Math.max(m, p.y + p.r), 0)
    const out: LaidLane = {
      lane: l.id,
      x: left,
      width: w,
      full: w * height ? (100 * area) / (w * height) : 0,
      high,
      tooFull: high > height + 0.01,
      cables: put.map((p) => ({ ...p, x: left + p.x })),
      rings: rings.map(({ group, ...r }) => {
        const b = held[l.id][group]
        return { number: b.number, id: b.id, name: b.name, ...r, x: left + r.x }
      }),
    }
    left += w
    return out
  })
}
