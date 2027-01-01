import type { Pt } from "@/components/floorplan/cable-route"

import {
  ASIDE,
  BUNDLE_CABLES,
  bundleOffsets,
  dropLines,
  flatColumns,
  roundColumns,
} from "./tray-drop"
import type { Offset } from "./tray-drop"
import { stretchAt, tighten } from "./tray-tighten"
import type { Rider, Spot, Stretch } from "./tray-tighten"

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
  /** Its own size, where that is not the usual one. */
  size?: TraySize
  /** With lanes: where its cables lie, as the server says. */
  laid?: LaidTray
}

/** A tray with lanes, seen from the end its run starts at: every cable's
 * middle from the left side and up from the floor, and the round bundles
 * (m). */
export interface LaidTray {
  /** Drawn against the way its run goes: its left is on the right. */
  reversed: boolean
  places: Map<string, [number, number]>
  rings: [number, number, number][]
}

/** Where a cable's end leaves for: a rack's opening, a cabinet's top, a
 * port. */
export interface LayEnd {
  /** The opening's middle, or with `own` the cable's place in it. */
  at: Pt
  own?: boolean
  /** The ends with one key and one medium leave together. */
  key: string
  /** The height it goes straight down (up) to; without one, a little way. */
  y?: number
  /** The opening: the way it is long, how long, and how deep (m). */
  axis?: Pt
  room?: [number, number]
  /** The cables lie from `at` on this way: beside a pole. */
  away?: Pt
  /** What they may lie on beside the opening: the top of the roof. */
  roof?: number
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
  /** The radius it bends in at each end (m). */
  bend: [number, number]
  /** Its middle through the trays, corners not yet rounded, A to B. */
  ride: V3[]
  /** From the tray's end of the ride on to `LayEnd.y`, per end (A, B). The
   * bends are in the points, but for the corner at the first of them. */
  exits: [V3[], V3[]]
  /** Its number among those it leaves with, of how many, and how far apart
   * they lie. */
  slot: [number, number]
  fan: [number, number]
  pitch: [number, number]
}

export interface RoomLay {
  cables: Map<string, CableLay>
  bundles: { points: V3[]; radius: number; count: number }[]
  /** What holds a lane's bundles together: a band round each, now and then. */
  straps: Strap[]
}

export interface Strap {
  at: V3
  /** The way the bundle runs. */
  u: Pt
  /** The cables it holds, seen from `at`: to the left of the way, up, and
   * their radius. */
  cables: [number, number, number][]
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

/** The bands round a bundle are this far apart (m). */
const STRAP_EVERY_M = 0.6
/** And this far from where its cables close up (m). */
const STRAP_OFF_M = 0.16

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
  const out: RoomLay = { cables: new Map(), bundles: [], straps: [] }
  const sizeOf = (t: number) => trays[t].size ?? size
  const list = [...cables]
    .sort((a, b) => (a.id < b.id ? -1 : 1))
    .map((c) => ({ c, legs: legsOf(c.way, c.trayIds, trays) }))
    .filter((x) => x.legs.length)
  const { root, sign } = networks(
    trays,
    list.map((x) => x.legs)
  )
  const segOf = (l: Leg): Seg => {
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
    const { laid } = trays[t]
    if (laid) return laidSection(laid, own, sizeOf(t), sign[t])
    let shared = whole.get(root[t])
    if (!shared) {
      const all = items.filter((x) =>
        x.legs.some((l) => l.tray >= 0 && root[l.tray] === root[t])
      )
      shared = layCables(
        all.map((x) => x.lay),
        sizeOf(t).width,
        sizeOf(t).height
      )
      whole.set(root[t], shared)
    }
    return shared.bundle && shared.places.size > own.length
      ? layCables(
          own.map((x) => x.lay),
          sizeOf(t).width,
          sizeOf(t).height
        )
      : shared
  })
  const placeOn = (id: string, tray: number) =>
    sections[tray]?.places.get(id) as Place

  // ── where each climbs out ──
  const fans = fansOf(items, segOf, placeOn, (tray) => trays[tray].floor)
  setFans(fans)
  // Where cables have left a bundle, the others lie close together again.
  const tight = trays.map((t, i) =>
    t.laid ? tightOf(t, i, items, fans) : new Map<string, Stretch[]>()
  )
  const spotOn = (id: string, tray: number, s: number) =>
    stretchAt(tight[tray].get(id) ?? [], s)?.places.get(id)
  for (const fan of fans) {
    const { laid, points } = trays[fan.tray]
    if (!laid) continue
    for (const e of fan.exits) {
      const s = startsOf(points)[segIndex(fan)] + e.s
      const at = spotOn(e.c.id, fan.tray, s)
      if (at) e.place = laidPlace(at, laid, sizeOf(fan.tray), sign[fan.tray])
    }
  }
  setFans(fans)
  dropFans(fans, trays, sizeOf)
  const exitOf = new Map<string, { fan: Fan; exit: Exit }>()
  for (const fan of fans)
    for (const exit of fan.exits)
      exitOf.set(`${exit.c.id}|${exit.end}`, { fan, exit })
  for (const { c, legs } of items) {
    const [a, b] = [0, 1].map(
      (e) => exitOf.get(`${c.id}|${e}`) as { fan: Fan; exit: Exit }
    )
    const own = legs.map((l) => ({ ...l }))
    own[0].a = along(a.fan.seg.a, a.fan.seg.u, a.exit.s)
    own[own.length - 1].b = along(b.fan.seg.a, b.fan.seg.u, b.exit.s)
    // Two fans over one stretch may have changed which end comes first.
    if (own.length === 1)
      own[0].dir = dot(sub(own[0].b, own[0].a), segOf(own[0]).u) < 0 ? -1 : 1
    out.cables.set(c.id, {
      dia: c.dia,
      bend: [a.fan.bend, b.fan.bend],
      ride: rideLine(
        own.flatMap((l) => cutLeg(l, trays, tight[l.tray]?.get(c.id))),
        ({ tray, seg, a: from, b: to }) => {
          const { laid, points, floor } = trays[tray]
          const at =
            laid &&
            spotOn(
              c.id,
              tray,
              (onTray(points, seg, from) + onTray(points, seg, to)) / 2
            )
          const p = at
            ? laidPlace(at, laid, sizeOf(tray), sign[tray])
            : placeOn(c.id, tray)
          return { u: p.u * sign[tray], y: floor + p.v }
        }
      ),
      exits: [a.exit.line, b.exit.line],
      slot: [a.exit.slot, b.exit.slot],
      fan: [a.fan.exits.length, b.fan.exits.length],
      pitch: [a.fan.pitch, b.fan.pitch],
    })
  }

  for (const [i, t] of trays.entries())
    if (t.laid) out.straps.push(...strapsOf(t, i, items, sizeOf(i), tight[i]))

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

/** How far along the tray each of its points is (m). */
function startsOf(points: readonly Pt[]): number[] {
  const out = [0]
  for (let i = 1; i < points.length; i++)
    out.push(out[i - 1] + len(sub(points[i], points[i - 1])))
  return out
}

/** How far along the tray a point of one of its stretches is (m). */
function onTray(points: readonly Pt[], seg: number, p: Pt): number {
  const a = points[seg]
  return startsOf(points)[seg] + dot(sub(p, a), unit(sub(points[seg + 1], a)))
}

const segIndex = (fan: Fan) => Number(fan.stretch.split(":")[1])

/** Each cable's places along a tray with lanes, where it is in a bundle. */
function tightOf(
  { laid, points }: LayTray,
  index: number,
  items: readonly { c: TrayCable; legs: readonly Leg[] }[],
  fans: readonly Fan[]
): Map<string, Stretch[]> {
  const { places, rings } = laid as LaidTray
  const starts = startsOf(points)
  // Where its ends really leave.
  const leaves = new Map<string, number>()
  for (const fan of fans)
    if (fan.tray === index)
      for (const e of fan.exits)
        leaves.set(`${e.c.id}|${e.end}`, starts[segIndex(fan)] + e.s)
  const riders = items.flatMap(({ c, legs }) => {
    const out: Rider[] = []
    legs.forEach((l, i) => {
      if (l.tray !== index) return
      const a =
        (i === 0 ? leaves.get(`${c.id}|0`) : undefined) ??
        onTray(points, l.seg, l.a)
      const b =
        (i === legs.length - 1 ? leaves.get(`${c.id}|1`) : undefined) ??
        onTray(points, l.seg, l.b)
      const last = i > 0 && legs[i - 1].tray === index ? out.at(-1) : undefined
      const [lo, hi] = [Math.min(a, b), Math.max(a, b)]
      if (last) {
        last.lo = Math.min(last.lo, lo)
        last.hi = Math.max(last.hi, hi)
      } else out.push({ id: c.id, r: c.dia / 2, lo, hi })
    })
    return out
  })
  const out = new Map<string, Stretch[]>()
  for (const ring of rings) {
    const [x, y, r] = ring
    const mine = riders.filter(({ id }) => {
      const at = places.get(id)
      return at && Math.hypot(at[0] - x, at[1] - y) < r
    })
    const way = tighten(ring, mine, places, starts[points.length - 1])
    for (const { id } of mine) out.set(id, way)
  }
  return out
}

/** A leg in parts, one for each place its cable has on the way. */
function cutLeg(
  leg: Leg,
  trays: readonly LayTray[],
  stretches: readonly Stretch[] | undefined
): Leg[] {
  if (!stretches || stretches.length < 2) return [leg]
  const { points } = trays[leg.tray]
  const [a, b] = [
    onTray(points, leg.seg, leg.a),
    onTray(points, leg.seg, leg.b),
  ]
  const cuts = stretches
    .map((x) => x.from)
    .filter((s) => (s - a) * (b - s) > 1e-6)
    .sort((p, q) => (p - q) * (b - a))
  const d = unit(sub(leg.b, leg.a))
  const at = [
    leg.a,
    ...cuts.map((s) => along(leg.a, d, Math.abs(s - a))),
    leg.b,
  ]
  return at.slice(1).map((p, i) => ({ ...leg, a: at[i], b: p }))
}

/** A place the lanes give, as the rest of the lay counts it. */
function laidPlace(
  at: Spot,
  { reversed }: LaidTray,
  { width }: TraySize,
  sign: 1 | -1
): Place {
  // `u` counts to the right of the way the tray is drawn, or by `sign` the
  // other way.
  const u = (at[0] - width / 2) * (reversed ? -1 : 1) * sign
  // What lies at the same millimetre leaves from the top down.
  return { u, v: at[1], col: -Math.round(u * 1000), above: -at[1] }
}

/** A tray's cross-section as its lanes have it. */
function laidSection(
  laid: LaidTray,
  cables: readonly { c: TrayCable }[],
  size: TraySize,
  sign: 1 | -1
): Section {
  const out: Section = { places: new Map(), height: 0, bundle: null }
  const missing: TrayCable[] = []
  for (const { c } of cables) {
    const at = laid.places.get(c.id)
    if (!at) {
      missing.push(c)
      continue
    }
    out.places.set(c.id, laidPlace(at, laid, size, sign))
    out.height = Math.max(out.height, at[1] + c.dia / 2)
  }
  // One that came while the room was open lies on top until it is read
  // again.
  missing.forEach((c, i) =>
    out.places.set(c.id, {
      u: 0,
      v: out.height + (i + 0.5) * (c.dia + GAP_M),
      col: 0,
      above: -out.height - i,
    })
  )
  return out
}

/** The bands round a tray's bundles, each round the cables that pass there. */
function strapsOf(
  tray: LayTray,
  index: number,
  items: readonly { c: TrayCable; legs: readonly Leg[] }[],
  { width }: TraySize,
  tight: ReadonlyMap<string, Stretch[]>
): Strap[] {
  const { places: given, rings, reversed } = tray.laid as LaidTray
  const out: Strap[] = []
  const starts = startsOf(tray.points)
  for (let seg = 0; seg + 1 < tray.points.length; seg++) {
    const a = tray.points[seg]
    const way = sub(tray.points[seg + 1], a)
    const u = unit(way)
    const here = items.flatMap(({ c, legs }) => {
      const at = given.get(c.id)
      if (!at) return []
      return legs
        .filter((l) => l.tray === index && l.seg === seg)
        .map((l) => {
          const s = [dot(sub(l.a, a), u), dot(sub(l.b, a), u)]
          return {
            id: c.id,
            at,
            r: c.dia / 2,
            lo: Math.min(...s),
            hi: Math.max(...s),
          }
        })
    })
    const n = Math.floor(len(way) / STRAP_EVERY_M)
    for (const [x, y, r] of rings) {
      const mine = here.filter((h) => Math.hypot(h.at[0] - x, h.at[1] - y) < r)
      for (let k = 0; k < n; k++) {
        let s = (k + 0.5) * (len(way) / n)
        // Round them where they lie close, not where they close up.
        const ways = mine.length ? (tight.get(mine[0].id) ?? []) : []
        const near = ways.find(
          (t) => Math.abs(t.from - starts[seg] - s) < STRAP_OFF_M
        )
        if (near) {
          const moved = near.from - starts[seg] + STRAP_OFF_M
          if (moved < len(way) - 0.05) s = moved
        }
        const places = stretchAt(ways, starts[seg] + s)?.places
        const on = mine.filter((h) => h.lo < s - 0.05 && h.hi > s + 0.05)
        if (on.length < 2) continue
        const turn = reversed ? -1 : 1
        const p = along(along(a, u, s), leftOf(u), (x - width / 2) * turn)
        out.push({
          at: [p[0], tray.floor + y, p[1]],
          u,
          cables: on.map((h) => {
            const at = places?.get(h.id) ?? h.at
            return [(at[0] - x) * turn, at[1] - y, h.r]
          }),
        })
      }
    }
  }
  return out
}

// ── out of the trays ─────────────────────────────────────────────────────

/** A stretch of tray: where it starts, its direction, and its left. */
interface Seg {
  a: Pt
  u: Pt
  len: number
  left: Pt
}

/** One cable's end on its way out of a tray. */
interface Exit {
  c: TrayCable
  legs: readonly Leg[]
  end: 0 | 1
  target: LayEnd
  place: Place
  want: number
  /** Its ride goes on this way along the tray from here. */
  to: 1 | -1
  /** Where it leaves, along the stretch, and in which row over the side. */
  s: number
  row: number
  slot: number
  line: V3[]
}

/** The cables of one medium that leave one stretch for one place. */
interface Fan {
  key: string
  stretch: string
  tray: number
  seg: Seg
  /** The side they leave over; the tray's left where they go up. */
  side: 1 | -1
  up: boolean
  exits: Exit[]
  pitch: number
  bend: number
  rows: number
  /** Every cable has a place of its own at the end. */
  own: boolean
}

function fansOf(
  items: readonly { c: TrayCable; legs: Leg[]; sides: (1 | -1)[] }[],
  segOf: (l: Leg) => Seg,
  placeOn: (id: string, tray: number) => Place,
  floorOf: (tray: number) => number
): Fan[] {
  const fans = new Map<string, Fan>()
  for (const { c, legs, sides } of items)
    for (const end of [0, 1] as const) {
      const l = legs[end === 0 ? 0 : legs.length - 1]
      const seg = segOf(l)
      const target = c.ends[end]
      const on = (p: Pt) => dot(sub(p, seg.a), seg.u)
      const want = Math.max(0, Math.min(seg.len, on(target.at)))
      const other =
        legs.length === 1
          ? on(c.ends[end === 0 ? 1 : 0].at) - want
          : (end === 0 ? 1 : -1) * l.dir
      const up = (target.y ?? -Infinity) > floorOf(l.tray)
      const side = up ? 1 : sides[end]
      const stretch = `${l.tray}:${l.seg}`
      const key = [stretch, target.key, c.medium, side, up].join("|")
      const fan: Fan = fans.get(key) ?? {
        key,
        stretch,
        tray: l.tray,
        seg,
        side,
        up,
        exits: [],
        pitch: 0,
        bend: 0,
        rows: 1,
        own: true,
      }
      fans.set(key, fan)
      fan.exits.push({
        c,
        legs,
        end,
        target,
        place: placeOn(c.id, l.tray),
        want,
        to: other < 0 ? -1 : 1,
        s: 0,
        row: 0,
        slot: 0,
        line: [],
      })
      fan.pitch = Math.max(fan.pitch, c.dia + GAP_M)
      fan.bend = Math.max(fan.bend, c.bend ?? BEND_BY_DIA * c.dia)
    }
  for (const f of fans.values())
    f.own = f.exits.every(
      ({ target: t }, i) =>
        t.own &&
        f.exits
          .slice(0, i)
          .every((o) => len(sub(o.target.at, t.at)) > f.pitch * 0.9)
    )
  return [...fans.values()].sort((a, b) => (a.key < b.key ? -1 : 1))
}

/** The order the cables of a fan lie in over the side. */
function inOrder(fan: Fan): Exit[] {
  const { seg, side, exits } = fan
  if (fan.own) {
    // As they lie at the end.
    const at = (e: Exit): Pt => [
      Math.round(dot(e.target.at, seg.u) * 1e4),
      Math.round(dot(e.target.at, seg.left) * side * 1e4),
    ]
    return [...exits].sort((a, b) => {
      const [p, q] = [at(a), at(b)]
      return p[0] - q[0] || p[1] - q[1]
    })
  }
  // First out is the outermost of the fan on the side its ride comes from,
  // so no cable crosses one that still lies in the tray.
  const first = (a: Exit, b: Exit) =>
    (a.place.col - b.place.col) * side ||
    a.place.above - b.place.above ||
    (a.c.id < b.c.id ? -1 : 1)
  return [
    ...exits.filter((e) => e.to < 0).sort(first),
    ...exits
      .filter((e) => e.to > 0)
      .sort(first)
      .reverse(),
  ]
}

/** Where along the tray each cable leaves, and in which row. */
function setFans(fans: readonly Fan[]) {
  for (const stretch of new Set(fans.map((f) => f.stretch))) {
    const list = fans.filter((f) => f.stretch === stretch)
    const { len: length } = list[0].seg
    const blocks = list.map((fan) => {
      fan.exits = inOrder(fan)
      const n = fan.exits.length
      const perRow = Math.floor(Math.min(FAN_M, length) / fan.pitch)
      fan.rows = Math.ceil(n / Math.max(1, perRow))
      return {
        want: fan.exits.reduce((a, e) => a + e.want, 0) / n,
        width: Math.ceil(n / fan.rows) * fan.pitch,
      }
    })
    const starts = spreadBlocks(blocks, length)
    list.forEach((fan, i) => {
      const { rows, side, seg } = fan
      const cols: Exit[][] = []
      for (let k = 0; k < fan.exits.length; k += rows)
        cols.push(
          fan.exits
            .slice(k, k + rows)
            // The lowest row for the one that lies nearest the side.
            .sort((a, b) => (b.place.u - a.place.u) * side)
        )
      fan.exits = cols.flat()
      // Never past the corner a cable is heading for.
      let move = 0
      fan.exits.forEach((e, k) => {
        e.slot = k
        e.row = k % rows
        e.s = starts[i] + (Math.floor(k / rows) + 0.5) * fan.pitch
        if (e.legs.length < 2) return
        const l = e.legs[e.end === 0 ? 0 : e.legs.length - 1]
        const stop = dot(sub(e.end === 0 ? l.b : l.a, seg.a), seg.u)
        const past = e.to > 0 ? stop - 0.05 - e.s : stop + 0.05 - e.s
        if (past * e.to < 0 && Math.abs(past) > Math.abs(move)) move = past
      })
      for (const e of fan.exits) e.s = Math.max(0, Math.min(length, e.s + move))
    })
  }
}

/** Some of a fan's cables, that go down as one. */
interface Bundle {
  fan: Fan
  exits: Exit[]
  /** Where it leaves, along the stretch: its middle. */
  s: number
  /** Its cables' places at the end, about `place`. */
  ends: Offset[]
  place: Pt | null
}

/** Every fan as bundles, and every cable's line down. */
function dropFans(
  fans: readonly Fan[],
  trays: readonly LayTray[],
  sizeOf: (tray: number) => TraySize
) {
  const openings = new Map<string, Bundle[]>()
  for (const fan of fans) {
    const { exits, rows, seg, side } = fan
    // Whole columns only: the cables of one stay over each other.
    const cols = Math.ceil(exits.length / rows)
    // A short way down leaves no room to gather many.
    const high = trays[fan.tray].floor - (exits[0].target.y ?? -Infinity)
    const each = Math.abs(high) < SHORT_M ? BUNDLE_CABLES / 2 : BUNDLE_CABLES
    const most = Math.max(1, Math.floor(each / rows))
    const n = fan.own ? 1 : Math.ceil(cols / most)
    const from = (k: number) => Math.round((k * cols) / n) * rows
    for (let k = 0; k < n; k++) {
      const part = exits.slice(from(k), from(k + 1))
      const mean = (f: (e: Exit) => number) =>
        part.reduce((a, e) => a + f(e), 0) / part.length
      const mid: Pt = [mean((e) => e.target.at[0]), mean((e) => e.target.at[1])]
      const key = part[0].target.key
      const list = openings.get(key) ?? []
      openings.set(key, list)
      list.push({
        fan,
        exits: part,
        s: mean((e) => e.s),
        place: fan.own ? mid : null,
        ends: fan.own
          ? part.map((e) => {
              const d = sub(e.target.at, mid)
              return [dot(d, seg.u), dot(d, seg.left) * side]
            })
          : [],
      })
    }
  }
  for (const list of openings.values()) {
    placeBundles(list, trays, sizeOf)
    for (const b of list)
      dropBundle(b, trays[b.fan.tray].floor, sizeOf(b.fan.tray))
  }
}

/** Less than this from the tray to the opening is a short way (m). */
const SHORT_M = 0.35

/** Air between two bundles in one opening (m). */
const BUNDLE_GAP_M = 0.006

/** The bundles that go to one opening, side by side in it: round, or flat
 * where they lie along the roof or the opening is too narrow. */
function placeBundles(
  list: readonly Bundle[],
  trays: readonly LayTray[],
  sizeOf: (tray: number) => TraySize
) {
  const free = list.filter((b) => !b.place)
  if (!free.length) return
  const { target } = free[0].exits[0]
  const axis = target.axis ?? free[0].fan.seg.u
  const across: Pt = target.away ?? leftOf(axis)
  const [wide, deep] = target.room ?? [0.2, 0.08]
  const width = (b: Bundle, d: Pt) => {
    const { u, left } = b.fan.seg
    const at = b.ends.map((o) => o[0] * dot(u, d) + o[1] * dot(left, d))
    return Math.max(...at) - Math.min(...at) + b.fan.pitch
  }
  const total = () =>
    free.reduce((a, b) => a + width(b, axis) + BUNDLE_GAP_M, -BUNDLE_GAP_M)
  const shape = (columns: (stacks: number, rows: number) => number[]) => {
    for (const { fan, exits, ends } of free) {
      const n = exits.length
      const cols = columns(Math.ceil(n / fan.rows), fan.rows)
      ends.splice(0, n, ...bundleOffsets(n, fan.rows, fan.pitch, cols))
    }
  }
  const flat = (high: number) =>
    shape((n, rows) => flatColumns(n, Math.floor(high / rows)))
  const lies = free.some(({ fan: { seg, side, tray, up } }) => {
    if (target.roof === undefined || up) return false
    const off = dot(sub(target.at, seg.a), seg.left) * side - sizeOf(tray).half
    return Math.abs(off) > ASIDE * (trays[tray].floor - target.roof) + 0.1
  })
  if (target.away) flat(1)
  else if (lies) flat(3)
  else shape(roundColumns)
  if (total() > wide) {
    // As high as it must be to fit, and at most as the opening is deep.
    const { pitch } = free[0].fan
    const most = Math.max(4, Math.floor(deep / pitch))
    for (let high = lies ? 4 : 2; high <= most; high++) {
      flat(high)
      if (total() <= wide) break
    }
  }
  const s = (b: Bundle) => dot(along(b.fan.seg.a, b.fan.seg.u, b.s), axis)
  free.sort((a, b) => s(a) - s(b) || (a.fan.key < b.fan.key ? -1 : 1))
  // In the middle; beside the cables that have their places there already,
  // on the side with more room.
  const taken = list
    .filter((b) => b.place)
    .flatMap((b) => b.exits.map((e) => dot(sub(e.target.at, target.at), axis)))
  let x = -total() / 2
  if (taken.length) {
    const [lo, hi] = [Math.min(...taken), Math.max(...taken)]
    x = -lo < hi ? lo - total() - 2 * BUNDLE_GAP_M : hi + 2 * BUNDLE_GAP_M
  }
  for (const b of free) {
    const w = width(b, axis)
    const off = target.away ? (width(b, across) - b.fan.pitch) / 2 : 0
    b.place = along(along(target.at, axis, x + w / 2), across, off)
    x += w + BUNDLE_GAP_M
  }
}

/** How far a cable without an end below goes down beside the tray (m). */
const HANG_M = 0.3

function dropBundle(b: Bundle, floor: number, size: TraySize) {
  const { fan, exits, ends } = b
  const { seg, side, up, pitch, bend } = fan
  const { target } = exits[0]
  const over: Pt = [seg.left[0] * side, seg.left[1] * side]
  const at = (u: number, y: number): V3 => {
    const p = along(along(seg.a, seg.u, b.s), over, u)
    return [p[0], y, p[1]]
  }
  // Out of the tray in a bend each way, whatever it lies on.
  const top = (list: readonly Exit[]) =>
    floor + Math.max(...list.map((e) => e.place.v)) + 2 * bend
  const rim = floor + size.rim + CLEAR_M + pitch / 2
  let from: V3
  let row: Offset[]
  if (up) {
    const mid = exits.reduce((a, e) => a + e.place.u, 0) / exits.length
    from = at(mid, top(exits) - bend)
    row = exits.map((e) => [e.s - b.s, e.place.u - mid])
  } else {
    const beside = fan.exits.reduce(
      (a, e) => Math.max(a, e.place.u * side + 2 * bend),
      size.half + CLEAR_M + pitch / 2
    )
    from = at(beside - bend, Math.max(rim, top(fan.exits)))
    row = exits.map((e) => [e.s - b.s, e.row * pitch])
  }
  // The line runs along the bundle's near side, its end is its middle's.
  const far = ends.map((o) => o[1])
  const half = fan.own ? 0 : (Math.min(...far) + Math.max(...far)) / 2
  const end = along(b.place as Pt, over, -half)
  const lines = dropLines(
    {
      from,
      over,
      rim: up ? null : bend,
      clear: up ? rim : floor - 0.02,
      to: [end[0], target.y ?? floor - HANG_M, end[1]],
      roof: target.roof,
      bend,
      pitch,
    },
    seg.u,
    row,
    ends
  )
  exits.forEach((e, i) => {
    const p = along(along(seg.a, seg.u, e.s), seg.left, e.place.u)
    e.line = up ? lines[i] : [[p[0], lines[i][0][1], p[1]], ...lines[i]]
  })
}

/** The line at each tray's place: corners where the shifted lines meet, so
 * neighbours keep their distance round a bend. */
function rideLine(
  legs: readonly Leg[],
  place: (leg: Leg) => { u: number; y: number }
): V3[] {
  let last = place(legs[0])
  let off = last.u * legs[0].dir
  const lines = legs.map((l) => {
    if (l.tray >= 0) {
      last = place(l)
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
