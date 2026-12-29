import type { Pt } from "@/components/floorplan/cable-route"

/**
 * Where each cable lies in a cable tray: a place of its own across the tray
 * and up from its floor, the same along the whole run. No drawing code, and
 * no memory: the same cables always get the same places.
 *
 * `layCables` fills one cross-section. `layTrays` turns that into runs
 * through the trays of a room: which trays share a section, where each cable
 * climbs over the side, and the round bundle of what does not fit.
 */

export type Medium = "fibre" | "copper" | "power"

/** Across the tray, power on its own side. */
const MEDIA: Medium[] = ["fibre", "copper", "power"]
/** Usual diameters (mm) where neither the cable nor its type has one: a
 * two-fibre cord, a Cat 6A cord, a C13 cord. */
const USUAL_MM: Record<Medium, number> = { fibre: 4, copper: 6.1, power: 8 }
/** Air between two cables (m). */
export const GAP_M = 0.00025
/** A medium starts on a line of this grid (m) while there is room, so one
 * more cable in the medium before it does not move this one. */
const ZONE_M = 0.02

export function mediumOf(type: string | null | undefined): Medium {
  const t = (type ?? "").toLowerCase()
  if (t.includes("power")) return "power"
  return /smf|mmf|fib|os[12]|om[1-5]|aoc/.test(t) ? "fibre" : "copper"
}

/** A cable's diameter in a tray (m). */
export function layDiameterM(
  type: string | null | undefined,
  outerMm?: number | null
): number {
  return (outerMm && outerMm > 0 ? outerMm : USUAL_MM[mediumOf(type)]) / 1000
}

// ── one cross-section ────────────────────────────────────────────────────

export interface LayCable {
  id: string
  dia: number
  medium: Medium
  /** The side it leaves over at both ends: 1 left, -1 right, 0 one of each. */
  side: 1 | 0 | -1
  /** Cables with the same ends share it, and lie together. */
  key: string
  /** How far it rides (m): the shortest lies nearest its side, so none has
   * to cross another on the way out. */
  ride: number
}

export interface Place {
  /** The centre: left of the tray's centre line, and up from its floor (m). */
  u: number
  v: number
  /** Counted from the side it leaves over, and from the top of its stack:
   * the order cables climb out in. */
  col: number
  above: number
  /** Did not fit: part of the round bundle on top. */
  bundled?: boolean
}

export interface Section {
  places: Map<string, Place>
  /** How high the cables lie, without the bundle (m). */
  height: number
  bundle: { count: number; radius: number } | null
}

function hash(s: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++)
    h = Math.imul(h ^ s.charCodeAt(i), 0x01000193)
  return h >>> 0
}

function mix(h: number, slot: number): number {
  let x = h ^ Math.imul(slot + 1, 0x9e3779b1)
  x = Math.imul(x ^ (x >>> 16), 0x85ebca6b)
  x = Math.imul(x ^ (x >>> 13), 0xc2b2ae35)
  return (x ^ (x >>> 16)) >>> 0
}

/** The order inside a stack of alike cables. Each slot goes to the one left
 * that scores highest for it, so a new cable takes one slot and only a few
 * others move up for it, wherever its id sorts. */
export function slotOrder(ids: readonly string[]): string[] {
  const left = [...ids].sort().map((id) => ({ id, h: hash(id) }))
  const out: string[] = []
  for (let slot = 0; left.length; slot++) {
    let best = 0
    let score = -1
    left.forEach((c, i) => {
      const s = mix(c.h, slot)
      if (s > score) [best, score] = [i, s]
    })
    out.push(left.splice(best, 1)[0].id)
  }
  return out
}

/** Longer than any ride (m). */
const AFTER = 1e5

/** Alike cables: one medium, one thickness, over one side. */
interface Kind {
  medium: Medium
  side: 1 | 0 | -1
  pitch: number
  /** The cables that lie together, by their ends, shortest ride first. */
  groups: Map<string, { ride: number; ids: string[] }>
  /** Stacks from the side they leave over, each from the bottom up. */
  cols: string[][]
}

/** Stacks of `n`: a stack for each group's own where `apart`, else all in a
 * row. What leaves first lies on top. */
function stacks(k: Kind, n: number, apart: boolean): string[][] {
  const groups = [...k.groups]
    .sort(([ka, a], [kb, b]) => {
      const far = Math.round((a.ride - b.ride) * 1000)
      return far || (ka < kb ? -1 : 1)
    })
    .map(([, g]) => slotOrder(g.ids))
  const out: string[][] = []
  for (const ids of apart ? groups : [groups.flat()])
    for (let i = 0; i < ids.length; i += n)
      out.push(apart ? ids.slice(i, i + n) : ids.slice(i, i + n).reverse())
  return out
}

/**
 * Fill a cross-section `width` by `height` (m): stacks of alike cables side
 * by side, a second layer only when the first is full, and what is left over
 * once it is full to the top as one round bundle.
 */
export function layCables(
  cables: readonly LayCable[],
  width: number,
  height: number
): Section {
  const kinds = new Map<string, Kind>()
  for (const c of cables) {
    const pitch = Math.round(c.dia * 1e5) / 1e5 + GAP_M
    const id = [c.medium, c.side, pitch].join("|")
    let k = kinds.get(id)
    if (!k) {
      k = { medium: c.medium, side: c.side, pitch, groups: new Map(), cols: [] }
      kinds.set(id, k)
    }
    const g = k.groups.get(c.key)
    if (g) {
      g.ids.push(c.id)
      g.ride = Math.min(g.ride, c.ride)
    } else k.groups.set(c.key, { ride: c.ride, ids: [c.id] })
  }
  // Left to right: those that leave left, those with an end on each side,
  // those that leave right.
  const list = [...kinds.values()].sort(
    (a, b) =>
      MEDIA.indexOf(a.medium) - MEDIA.indexOf(b.medium) ||
      b.side - a.side ||
      a.pitch - b.pitch
  )

  const layers = (k: Kind, h: number) =>
    Math.max(1, Math.floor((h + 1e-9) / k.pitch))
  const need = (h: number, apart: boolean) =>
    list.reduce((w, k) => {
      const counts = [...k.groups.values()].map((g) => g.ids.length)
      const n = layers(k, h)
      const cols = apart
        ? counts.reduce((c, x) => c + Math.ceil(x / n), 0)
        : Math.ceil(counts.reduce((c, x) => c + x, 0) / n)
      return w + cols * k.pitch
    }, 0)
  // The lowest pile that fits. Racks keep stacks of their own while there is
  // room: then a new cable moves only those of its own rack.
  const heights = new Set<number>()
  for (const k of list)
    for (let n = 1; n * k.pitch <= height + 1e-9; n++) heights.add(n * k.pitch)
  const h =
    [...heights]
      .sort((a, b) => a - b)
      .find((x) => need(x, false) <= width + 1e-9) ?? height
  if (need(h, false) > width + 1e-9 && cables.some((c) => c.side))
    // Nearly full: the cables of both sides share stacks, still in order
    // from left to right.
    return layCables(
      cables.map((c) => ({
        ...c,
        side: 0,
        key: `${c.side}|${c.key}`,
        ride: c.side === 1 ? c.ride : c.side ? 2 * AFTER - c.ride : AFTER,
      })),
      width,
      height
    )
  const apart = need(h, true) <= width + 1e-9
  for (const k of list) k.cols = stacks(k, layers(k, h), apart)

  const wide = (ks: readonly Kind[]) =>
    ks.reduce((w, k) => w + k.cols.length * k.pitch, 0)
  const spill: string[] = []
  let used = wide(list)
  while (used > width + 1e-9) {
    const k = list.reduce((a, b) => (b.cols.length > a.cols.length ? b : a))
    spill.push(...(k.cols.pop() ?? []))
    used -= k.pitch
  }

  const places = new Map<string, Place>()
  // The free width stays in the middle: power, and what leaves to the right
  // at the end of the row, is packed from the right.
  const fromRight = (k: Kind) => k.medium === "power" || k.side === -1
  let split = list.length
  while (split > 0 && fromRight(list[split - 1])) split--
  const put = (k: Kind, col: string[], at: number, side: 1 | -1) =>
    col.forEach((id, i) =>
      places.set(id, {
        u: (width / 2 - (at + k.pitch / 2)) * side,
        v: (i + 0.5) * k.pitch,
        col: 0,
        above: col.length - 1 - i,
      })
    )
  let free = width - used
  let x = 0
  list.slice(0, split).forEach((k, i) => {
    if (i && k.medium !== list[i - 1].medium) {
      const next = Math.ceil(x / ZONE_M - 1e-9) * ZONE_M
      if (next - x <= free) {
        free -= next - x
        x = next
      }
    }
    for (const col of k.side === -1 ? [...k.cols].reverse() : k.cols) {
      put(k, col, x, 1)
      x += k.pitch
    }
  })
  x = 0
  for (const k of list.slice(split).reverse())
    for (const col of k.side === 1 ? [...k.cols].reverse() : k.cols) {
      put(k, col, x, -1)
      x += k.pitch
    }
  let top = 0
  for (const k of list)
    for (const c of k.cols) top = Math.max(top, c.length * k.pitch)

  let bundle: Section["bundle"] = null
  if (spill.length) {
    const dia = new Map(cables.map((c) => [c.id, c.dia]))
    const area = spill.reduce((a, id) => a + (dia.get(id) ?? 0) ** 2 / 4, 0)
    // Round cables fill about three quarters of a round bundle.
    const radius = Math.min(BUNDLE_MAX_M, Math.sqrt(area / 0.75))
    bundle = { count: spill.length, radius }
    for (const id of spill)
      places.set(id, { u: 0, v: top + radius, col: 0, above: 0, bundled: true })
  }
  // Columns by where they really lie.
  const us = [...new Set([...places.values()].map((p) => p.u))].sort(
    (a, b) => b - a
  )
  const at = new Map(us.map((u, i) => [u, i]))
  for (const p of places.values()) p.col = at.get(p.u) ?? 0
  return { places, height: top, bundle }
}

/** The thickest the round bundle is drawn. */
export const BUNDLE_MAX_M = 0.05

// ── through the trays of a room ──────────────────────────────────────────

export interface LayTray {
  id: string
  /** World x/z (m). */
  points: Pt[]
  /** The height a cable's underside rests at. */
  floor: number
}

/** A cable's end: the line it goes up or down beside the tray. */
export interface LayEnd {
  at: Pt
  /** The ends with one key leave as one fan: a rack's. */
  key: string
}

export interface TrayCable {
  id: string
  dia: number
  /** The smallest radius it may bend in (m), where that is known. */
  bend?: number
  medium: Medium
  /** Its way through the trays, from the first point on one to the last. */
  way: Pt[]
  trayIds: readonly string[]
  ends: [LayEnd, LayEnd]
}

export type V3 = [number, number, number]

export interface CableLay {
  dia: number
  /** Its middle through the trays, corners not yet rounded, A to B. */
  ride: V3[]
  /** From the tray's end of the ride over the side, per end (A, B). */
  exits: [V3[], V3[]]
  /** Its number in the fan at each end, of how many, and how far apart the
   * fan is. */
  slot: [number, number]
  fan: [number, number]
  pitch: [number, number]
}

export interface RoomLay {
  cables: Map<string, CableLay>
  bundles: { points: V3[]; radius: number; count: number }[]
}

export interface TraySize {
  /** Between the sides, and how high the cables may lie (m). */
  width: number
  height: number
  /** From a cable's resting height to over the side, and the outside of it
   * from the centre line. */
  rim: number
  half: number
}

/** A fan is at most this wide (m); more cables leave in a second row over
 * the first. */
const FAN_M = 0.4
/** Room over the rim and beside it (m). */
const CLEAR_M = 0.006
/** How a cable's own arc grows with its thickness. */
export const BEND_BY_DIA = 4

interface Leg {
  /** -1: a short link between two trays that nearly meet. */
  tray: number
  seg: number
  a: Pt
  b: Pt
  /** With the tray's own direction, or against it. */
  dir: 1 | -1
}

const sub = (a: Pt, b: Pt): Pt => [a[0] - b[0], a[1] - b[1]]
const len = (a: Pt) => Math.hypot(a[0], a[1])
const dot = (a: Pt, b: Pt) => a[0] * b[0] + a[1] * b[1]
const cross = (a: Pt, b: Pt) => a[0] * b[1] - a[1] * b[0]
const unit = (a: Pt): Pt => {
  const l = len(a) || 1
  return [a[0] / l, a[1] / l]
}
const along = (p: Pt, d: Pt, t: number): Pt => [
  p[0] + d[0] * t,
  p[1] + d[1] * t,
]
/** Left of a direction, as `offsetPolyline` counts it. */
const leftOf = (d: Pt): Pt => [-d[1], d[0]]

/** The tray stretches a way rides, in order. */
function legsOf(
  way: readonly Pt[],
  ids: readonly string[],
  trays: readonly LayTray[]
): Leg[] {
  const mine = trays.flatMap((t, i) => (ids.includes(t.id) ? [i] : []))
  const on = (a: Pt, b: Pt) => {
    let best: { tray: number; seg: number } | null = null
    let off = 0.02
    for (const tray of mine) {
      const pts = trays[tray].points
      for (let seg = 0; seg + 1 < pts.length; seg++) {
        const v = sub(pts[seg + 1], pts[seg])
        const l = len(v)
        if (l < 1e-6) continue
        const u = unit(v)
        const far = (p: Pt) => {
          const t = Math.max(0, Math.min(l, dot(sub(p, pts[seg]), u)))
          return len(sub(p, along(pts[seg], u, t)))
        }
        const d = Math.max(far(a), far(b))
        if (d < off) [off, best] = [d, { tray, seg }]
      }
    }
    return best
  }
  const legs: Leg[] = []
  for (let i = 0; i + 1 < way.length; i++) {
    const [a, b] = [way[i], way[i + 1]]
    const only = way.length === 2
    if (len(sub(b, a)) < 1e-4 && !only) continue
    const hit = on(a, b)
    const last = legs.at(-1)
    if (!hit) {
      legs.push({ tray: -1, seg: -1, a, b, dir: 1 })
      continue
    }
    if (last && last.tray === hit.tray && last.seg === hit.seg) {
      last.b = b
      continue
    }
    const pts = trays[hit.tray].points
    const u = sub(pts[hit.seg + 1], pts[hit.seg])
    legs.push({ ...hit, a, b, dir: dot(sub(b, a), u) < 0 ? -1 : 1 })
  }
  while (legs.length && legs[0].tray < 0) legs.shift()
  while (legs.length && legs[legs.length - 1].tray < 0) legs.pop()
  return legs
}

/** Which trays belong to one run, and which way round each counts its left,
 * so that a cable that goes on into the next tray stays on its side. */
function networks(trays: readonly LayTray[], ways: readonly Leg[][]) {
  const votes = new Map<string, number>()
  for (const legs of ways) {
    const real = legs.filter((l) => l.tray >= 0)
    for (let i = 1; i < real.length; i++) {
      const [p, q] = [real[i - 1], real[i]]
      if (p.tray === q.tray) continue
      const k = p.tray < q.tray ? `${p.tray}:${q.tray}` : `${q.tray}:${p.tray}`
      votes.set(k, (votes.get(k) ?? 0) + p.dir * q.dir)
    }
  }
  const root = trays.map((_, i) => i)
  const sign: (1 | -1)[] = trays.map(() => 1)
  const pairs = [...votes].sort(
    (a, b) => Math.abs(b[1]) - Math.abs(a[1]) || (a[0] < b[0] ? -1 : 1)
  )
  for (const [k, v] of pairs) {
    const [a, b] = k.split(":").map(Number)
    if (root[a] === root[b]) continue
    const flip = (v < 0 ? -1 : 1) * sign[a] * sign[b]
    const from = root[b]
    root.forEach((r, i) => {
      if (r !== from) return
      root[i] = root[a]
      if (flip < 0) sign[i] = sign[i] === 1 ? -1 : 1
    })
  }
  return { root, sign }
}

/** Spread blocks of these widths over `[0, length]`, each as near its wish
 * as the others let it. Returns their starts. */
export function spreadBlocks(
  blocks: readonly { want: number; width: number }[],
  length: number
): number[] {
  const order = blocks
    .map((_, i) => i)
    .sort((a, b) => blocks[a].want - blocks[b].want || a - b)
  const runs: { ids: number[]; width: number; sum: number }[] = []
  for (const i of order) {
    let run = {
      ids: [i],
      width: blocks[i].width,
      sum: blocks[i].want - blocks[i].width / 2,
    }
    for (;;) {
      const prev = runs.at(-1)
      if (
        !prev ||
        prev.sum / prev.ids.length + prev.width <= run.sum / run.ids.length
      )
        break
      runs.pop()
      run = {
        ids: [...prev.ids, ...run.ids],
        width: prev.width + run.width,
        sum: prev.sum + run.sum - prev.width * run.ids.length,
      }
    }
    runs.push(run)
  }
  const out = blocks.map(() => 0)
  const starts = runs.map((r) => r.sum / r.ids.length)
  // Then inside the tray, from both ends.
  let hi = length
  for (let r = runs.length - 1; r >= 0; r--) {
    starts[r] = Math.min(starts[r], hi - runs[r].width)
    hi = starts[r]
  }
  let lo = 0
  for (let r = 0; r < runs.length; r++) {
    starts[r] = Math.max(starts[r], lo)
    lo = starts[r] + runs[r].width
    let x = starts[r]
    for (const i of runs[r].ids) {
      out[i] = x
      x += blocks[i].width
    }
  }
  return out
}

export function layTrays(
  trays: readonly LayTray[],
  cables: readonly TrayCable[],
  size: TraySize
): RoomLay {
  const out: RoomLay = { cables: new Map(), bundles: [] }
  const list = [...cables]
    .sort((a, b) => (a.id < b.id ? -1 : 1))
    .map((c) => ({ c, legs: legsOf(c.way, c.trayIds, trays) }))
    .filter((x) => x.legs.length)
  const { root, sign } = networks(
    trays,
    list.map((x) => x.legs)
  )
  const segOf = (l: Leg) => {
    const pts = trays[l.tray].points
    const u = unit(sub(pts[l.seg + 1], pts[l.seg]))
    const left = leftOf(u)
    const s = sign[l.tray]
    return {
      a: pts[l.seg],
      u,
      len: len(sub(pts[l.seg + 1], pts[l.seg])),
      left: [left[0] * s, left[1] * s] as Pt,
    }
  }
  const items = list.map(({ c, legs }) => {
    const sides = [legs[0], legs[legs.length - 1]].map((l, e) => {
      const f = segOf(l)
      return dot(sub(c.ends[e].at, f.a), f.left) >= 0 ? 1 : -1
    }) as (1 | -1)[]
    const lay: LayCable = {
      id: c.id,
      dia: c.dia,
      medium: c.medium,
      side: sides[0] === sides[1] ? sides[0] : 0,
      key: [c.ends[0].key, c.ends[1].key].sort().join(">"),
      ride: legs.reduce((n, l) => n + len(sub(l.b, l.a)), 0),
    }
    return { c, legs, sides, lay }
  })

  // One section for all the trays of a run while it holds them: then no
  // cable moves over on the way. Else each tray for itself.
  const whole = new Map<number, Section>()
  const sections = trays.map((_, t): Section | null => {
    const own = items.filter((x) => x.legs.some((l) => l.tray === t))
    if (!own.length) return null
    let shared = whole.get(root[t])
    if (!shared) {
      const all = items.filter((x) =>
        x.legs.some((l) => l.tray >= 0 && root[l.tray] === root[t])
      )
      shared = layCables(
        all.map((x) => x.lay),
        size.width,
        size.height
      )
      whole.set(root[t], shared)
    }
    return shared.bundle && shared.places.size > own.length
      ? layCables(
          own.map((x) => x.lay),
          size.width,
          size.height
        )
      : shared
  })
  const placeOn = (id: string, tray: number) =>
    sections[tray]?.places.get(id) as Place

  // ── where each climbs out ──
  interface Exit {
    item: (typeof items)[number]
    end: 0 | 1
    want: number
    /** Its ride goes on this way along the tray from here. */
    to: 1 | -1
    order: [number, number]
  }
  const fans = new Map<string, Map<string, Exit[]>>()
  for (const item of items)
    for (const end of [0, 1] as const) {
      const l = item.legs[end === 0 ? 0 : item.legs.length - 1]
      const f = segOf(l)
      const want = Math.max(
        0,
        Math.min(f.len, dot(sub(item.c.ends[end].at, f.a), f.u))
      )
      const other =
        item.legs.length === 1
          ? dot(sub(item.c.ends[end === 0 ? 1 : 0].at, f.a), f.u) - want
          : (end === 0 ? 1 : -1) * l.dir
      const p = placeOn(item.c.id, l.tray)
      const seg = `${l.tray}:${l.seg}`
      const byKey = fans.get(seg) ?? new Map<string, Exit[]>()
      fans.set(seg, byKey)
      const k = `${item.c.ends[end].key}|${item.sides[end]}`
      const fan = byKey.get(k) ?? []
      byKey.set(k, fan)
      fan.push({
        item,
        end,
        want,
        to: other < 0 ? -1 : 1,
        // From the side it leaves over, then from the top down.
        order: [p.col * item.sides[end], p.above],
      })
    }
  const exitAt = new Map<
    string,
    { s: number; row: number; slot: number; fan: number; pitch: number }
  >()
  for (const byKey of fans.values()) {
    const { len: length } = segOf(
      (() => {
        const e = byKey.values().next().value?.[0] as Exit
        return e.item.legs[e.end === 0 ? 0 : e.item.legs.length - 1]
      })()
    )
    const keys = [...byKey.keys()].sort()
    const blocks = keys.map((k) => {
      const fan = byKey.get(k) as Exit[]
      // First out is the outermost of the fan on the side its ride comes
      // from, so no cable crosses one that still lies in the tray.
      const first = (a: Exit, b: Exit) =>
        a.order[0] - b.order[0] ||
        a.order[1] - b.order[1] ||
        (a.item.c.id < b.item.c.id ? -1 : 1)
      const seq = [
        ...fan.filter((e) => e.to < 0).sort(first),
        ...fan
          .filter((e) => e.to > 0)
          .sort(first)
          .reverse(),
      ]
      const pitch = Math.max(...fan.map((e) => e.item.c.dia)) + GAP_M
      const perRow = Math.max(1, Math.floor(Math.min(FAN_M, length) / pitch))
      const rows = Math.ceil(seq.length / perRow)
      const cols = Math.ceil(seq.length / rows)
      const want = fan.reduce((n, e) => n + e.want, 0) / fan.length
      return { seq, pitch, rows, cols, want, width: cols * pitch }
    })
    const starts = spreadBlocks(blocks, length)
    blocks.forEach((b, i) =>
      b.seq.forEach((e, slot) =>
        exitAt.set(`${e.item.c.id}|${e.end}`, {
          s: starts[i] + (Math.floor(slot / b.rows) + 0.5) * b.pitch,
          row: slot % b.rows,
          slot,
          fan: b.seq.length,
          pitch: b.pitch,
        })
      )
    )
  }

  for (const { c, legs, sides } of items) {
    const ends = [legs[0], legs[legs.length - 1]].map((l, e) => {
      const f = segOf(l)
      const x = exitAt.get(`${c.id}|${e}`) as {
        s: number
        row: number
        slot: number
        fan: number
        pitch: number
      }
      let { s } = x
      // Never past the corner it is heading for.
      if (legs.length > 1) {
        const stop = dot(sub(e === 0 ? l.b : l.a, f.a), f.u)
        const to = (e === 0 ? 1 : -1) * l.dir
        s =
          to > 0
            ? Math.min(s, Math.max(0, stop - 0.05))
            : Math.max(s, Math.min(f.len, stop + 0.05))
      }
      const p = placeOn(c.id, l.tray)
      const sec = sections[l.tray] as Section
      const pile = Math.max(
        size.rim,
        sec.height + (sec.bundle ? sec.bundle.radius * 2 : 0)
      )
      const y = trays[l.tray].floor + pile + CLEAR_M + (x.row + 0.5) * x.pitch
      const arc = 2 * (c.bend ?? BEND_BY_DIA * c.dia)
      const side = sides[e]
      const beside =
        Math.max(size.half + CLEAR_M + c.dia / 2, p.u * side + arc) +
        x.row * x.pitch
      const at = (u: number, h: number): V3 => {
        const q = along(along(f.a, f.u, s), f.left, u)
        return [q[0], h, q[1]]
      }
      const down = trays[l.tray].floor - Math.max(0.03, arc / 2)
      return {
        start: along(f.a, f.u, s),
        exit: [at(p.u, y), at(side * beside, y), at(side * beside, down)],
        ...x,
      }
    })
    const own = legs.map((l) => ({ ...l }))
    own[0].a = ends[0].start
    own[own.length - 1].b = ends[1].start
    // Two fans over one stretch may have changed which end comes first.
    if (own.length === 1)
      own[0].dir = dot(sub(own[0].b, own[0].a), segOf(own[0]).u) < 0 ? -1 : 1
    out.cables.set(c.id, {
      dia: c.dia,
      ride: rideLine(own, (tray) => {
        const p = placeOn(c.id, tray)
        return { u: p.u * sign[tray], y: trays[tray].floor + p.v }
      }),
      exits: [ends[0].exit, ends[1].exit],
      slot: [ends[0].slot, ends[1].slot],
      fan: [ends[0].fan, ends[1].fan],
      pitch: [ends[0].pitch, ends[1].pitch],
    })
  }

  // ── the bundle of what does not fit ──
  trays.forEach((t, i) => {
    const sec = sections[i]
    if (!sec?.bundle) return
    for (let seg = 0; seg + 1 < t.points.length; seg++) {
      let lo = Infinity
      let hi = -Infinity
      const u = unit(sub(t.points[seg + 1], t.points[seg]))
      for (const { c, legs } of items)
        for (const l of legs)
          if (l.tray === i && l.seg === seg && sec.places.get(c.id)?.bundled)
            for (const p of [l.a, l.b]) {
              const s = dot(sub(p, t.points[seg]), u)
              lo = Math.min(lo, s)
              hi = Math.max(hi, s)
            }
      if (hi - lo < 0.05) continue
      const y = t.floor + sec.height + sec.bundle.radius
      const p = (s: number): V3 => {
        const q = along(t.points[seg], u, s)
        return [q[0], y, q[1]]
      }
      out.bundles.push({ points: [p(lo), p(hi)], ...sec.bundle })
    }
  })
  return out
}

/** The line at each tray's place: corners where the shifted lines meet, so
 * neighbours keep their distance round a bend. */
function rideLine(
  legs: readonly Leg[],
  place: (tray: number) => { u: number; y: number }
): V3[] {
  let last = place(legs[0].tray)
  let off = last.u * legs[0].dir
  const lines = legs.map((l) => {
    if (l.tray >= 0) {
      last = place(l.tray)
      off = last.u * l.dir
    }
    const d = unit(sub(l.b, l.a))
    const n = leftOf(d)
    return { l, d, n, off, y: last.y }
  })
  const pt = (p: Pt, y: number): V3 => [p[0], y, p[1]]
  const first = lines[0]
  const out: V3[] = [pt(along(first.l.a, first.n, first.off), first.y)]
  for (let i = 1; i < lines.length; i++) {
    const [p, q] = [lines[i - 1], lines[i]]
    const joint = q.l.a
    const turn = cross(p.d, q.d)
    const a = along(joint, p.n, p.off)
    const b = along(joint, q.n, q.off)
    let meet: Pt | null = null
    if (Math.abs(turn) > 0.2) {
      const m = along(a, p.d, cross(sub(b, a), q.d) / turn)
      if (
        len(sub(m, joint)) <
        4 * Math.max(Math.abs(p.off), Math.abs(q.off)) + 0.01
      )
        meet = m
    }
    if (meet) {
      out.push(pt(meet, p.y))
      if (Math.abs(p.y - q.y) > 1e-4) out.push(pt(meet, q.y))
    } else if (len(sub(a, b)) < 1e-4 && Math.abs(p.y - q.y) < 1e-4) {
      out.push(pt(a, p.y))
    } else {
      // Straight on, to another place: over in a slant.
      out.push(
        pt(along(a, p.d, -Math.min(0.1, len(sub(p.l.b, p.l.a)) / 3)), p.y)
      )
      out.push(
        pt(along(b, q.d, Math.min(0.1, len(sub(q.l.b, q.l.a)) / 3)), q.y)
      )
    }
  }
  const end = lines[lines.length - 1]
  out.push(pt(along(end.l.b, end.n, end.off), end.y))
  return out
}
