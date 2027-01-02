import type {
  CabinetDuct,
  CabinetHole,
  CabinetHoleSide,
  DinRail,
} from "@/lib/api"
import { roundCorners } from "@/lib/cord-run"
import type { PlateBox } from "@/lib/photo-calibration"
import { SLOT_MM, SLOT_PITCH_MM, ductRect, railRect } from "@/lib/plate-parts"

import { CABINET_WALL_M, PLATE_STANDOFF_M, PLATE_T_M } from "./cabinet-geometry"
import { layCables } from "./tray-lay"
import type { LayCable, Medium } from "./tray-lay"

/**
 * Which way the cables of an open cabinet take, and where each lies. Nothing
 * of it is stored: a cable leaves its port over the front of its device,
 * goes into the wiring duct beside it, along the ducts, and out again. Where
 * there is no duct it takes the free strips between the rails, and the sides
 * of the plate to get from one to the next. No drawing code.
 *
 * Everything is in plate millimetres: x from the plate's left, y from its
 * top, f off its face.
 */

export type P3 = [number, number, number]

/** A duct's walls, its base and its lid, mm. */
export const DUCT_WALL_MM = 1.5
export const DUCT_BASE_MM = 2
export const DUCT_LID_MM = 1.5

export interface PlateToLay {
  /** The plate. */
  width: number
  height: number
  /** The cabinet outside. */
  outer: { width: number; height: number; depth: number }
  rails: readonly Pick<DinRail, "x_mm" | "y_mm" | "length_mm" | "profile">[]
  ducts: readonly CabinetDuct[]
  /** The devices on the rails, as they cover the plate. */
  bodies: readonly PlateBox[]
  /** How far the deepest of them stands off it. */
  front: number
}

/** A cable's end: a port on a device's front, or its place in a hole. */
export type LayEnd =
  | {
      kind: "port"
      at: P3
      /** Where its plug's cable leaves it, when one is drawn. */
      lead?: P3
      body?: PlateBox
    }
  | { kind: "entry"; at: P3; side: CabinetHoleSide }

export interface CabinetWay {
  id: string
  /** Its diameter and its tightest bend, mm. */
  dia: number
  bend: number
  medium: Medium
  a: LayEnd
  b: LayEnd
}

// ── where a cable can lie ────────────────────────────────────────────────

/** A straight stretch for cables: in a duct, or a free strip of the plate. */
export interface Channel {
  dir: "h" | "v"
  duct: CabinetDuct | null
  /** Along it. */
  from: number
  to: number
  /** The room across it. */
  lo: number
  hi: number
  /** The height its cables lie from, and how much there is. */
  floor: number
  high: number
  /** What a millimetre of it counts, against one in a duct. */
  cost: number
}

/** Free strips narrower than this take no cables; wider ones use only the
 * middle. */
const STRIP_MIN = 8
const STRIP_MAX = 50
const mid = (c: Channel) => (c.lo + c.hi) / 2

/** The plate's edges out to the cabinet's walls: the box is drawn with the
 * plate in its middle. */
function reach(plate: PlateToLay) {
  const wall = CABINET_WALL_M * 1000 + 2
  const x = Math.max(0, (plate.outer.width - plate.width) / 2 - wall)
  const y = Math.max(0, (plate.outer.height - plate.height) / 2 - wall)
  return { x0: -x, x1: plate.width + x, y0: -y, y1: plate.height + y }
}

export function channelsOf(plate: PlateToLay): Channel[] {
  const { ducts } = plate
  const { x0, x1, y0, y1 } = reach(plate)
  const out: Channel[] = ducts.map((duct) => {
    const r = ductRect(duct)
    const upright = duct.orientation === "vertical"
    const inset = DUCT_WALL_MM + 0.5
    const [at, across] = upright ? [r.x, r.w] : [r.y, r.h]
    const from = upright ? r.y : r.x
    return {
      dir: upright ? "v" : "h",
      duct,
      from,
      to: from + (upright ? r.h : r.w),
      lo: at + inset,
      hi: at + across - inset,
      floor: DUCT_BASE_MM,
      high: Math.max(4, duct.depth_mm - DUCT_BASE_MM - DUCT_LID_MM - 1),
      cost: 1,
    }
  })
  const gear = [
    ...plate.rails.map(railRect),
    ...plate.bodies.map((b) => ({ x: b.x, y: b.y, w: b.width, h: b.height })),
  ]
  const lying = [...gear, ...ducts.map(ductRect)]

  // The strips right across that nothing lies in.
  const across = [...gear, ...ducts.filter(isLevel).map(ductRect)].sort(
    (a, b) => a.y - b.y
  )
  let y = y0
  for (const r of [...across, { x: 0, y: y1, w: 0, h: 0 }]) {
    const free = r.y - y
    if (free >= STRIP_MIN) {
      const use = Math.min(STRIP_MAX, free - 2)
      // At the top and the bottom they keep to the gear.
      const m =
        y === y0
          ? r.y - 1 - use / 2
          : r.y === y1
            ? y + 1 + use / 2
            : y + free / 2
      out.push({
        dir: "h",
        duct: null,
        from: x0,
        to: x1,
        lo: m - use / 2,
        hi: m + use / 2,
        floor: 3,
        high: STRIP_MAX,
        cost: ducts.length ? 4 : 1,
      })
    }
    y = Math.max(y, r.y + r.h)
  }

  // Down both sides of the plate, beside everything; without room there,
  // over the ends of what is in the way.
  const overDucts = Math.max(0, ...ducts.map((d) => d.depth_mm)) + 6
  for (const left of [true, false]) {
    const room = (rects: typeof gear) =>
      left
        ? Math.min(x1, ...rects.map((r) => r.x)) - x0
        : x1 - Math.max(x0, ...rects.map((r) => r.x + r.w))
    let use = room(lying) - 2
    let floor = 3
    if (use < STRIP_MIN) {
      use = room(gear) - 2
      floor = ducts.length ? overDucts : 3
    }
    if (use < STRIP_MIN) {
      use = 20
      floor = plate.front + 6
    }
    use = Math.min(40, use)
    out.push({
      dir: "v",
      duct: null,
      from: y0,
      to: y1,
      lo: left ? x0 : x1 - use,
      hi: left ? x0 + use : x1,
      floor,
      high: STRIP_MAX,
      cost: ducts.length ? 2.5 : 1,
    })
  }
  return out
}

const isLevel = (d: CabinetDuct) => d.orientation === "horizontal"

// ── which way ────────────────────────────────────────────────────────────

/** How many devices a straight line on the plate runs over. */
function crossed(
  bodies: readonly PlateBox[],
  a: [number, number],
  b: [number, number],
  own?: PlateBox
): number {
  const [x0, x1] = [Math.min(a[0], b[0]), Math.max(a[0], b[0])]
  const [y0, y1] = [Math.min(a[1], b[1]), Math.max(a[1], b[1])]
  return bodies.filter(
    (r) =>
      r !== own &&
      x1 > r.x + 0.5 &&
      x0 < r.x + r.width - 0.5 &&
      y1 > r.y + 0.5 &&
      y0 < r.y + r.height - 0.5
  ).length
}

/** An end's way into a channel: where along it, and what it counts. */
interface Access {
  channel: number
  at: number
  cost: number
  /** It runs over other devices on the way. */
  over: boolean
}

const TURN = 30
const CROSS = 500

function accessOf(
  plate: PlateToLay,
  channels: readonly Channel[],
  end: LayEnd
): Access[] {
  const [x, y] = end.at
  const own = end.kind === "port" ? end.body : undefined
  return channels.map((c, channel) => {
    const level = c.dir === "h"
    const [along, across] = level ? [x, y] : [y, x]
    const off = Math.max(c.lo - across, across - c.hi, 0)
    const edge = Math.min(Math.max(across, c.lo), c.hi)
    const n = crossed(plate.bodies, [x, y], level ? [x, edge] : [edge, y], own)
    // Past the channel's end it runs on in line with it.
    const past = Math.max(c.from - along, along - c.to, 0)
    return {
      channel,
      at: along,
      cost: 2 * off + 3 * past + CROSS * n + TURN,
      over: n > 0,
    }
  })
}

interface Joint {
  h: number
  v: number
  x: number
  y: number
  cost: number
}

/** Where a level channel meets an upright one. */
function jointsOf(plate: PlateToLay, channels: readonly Channel[]): Joint[] {
  const out: Joint[] = []
  channels.forEach((h, i) => {
    if (h.dir !== "h") return
    channels.forEach((v, k) => {
      if (v.dir !== "v") return
      const [x, y] = [mid(v), mid(h)]
      const past =
        Math.max(h.from - v.hi, v.lo - h.to, 0) +
        Math.max(v.from - h.hi, h.lo - v.to, 0)
      // Between two ducts a cable goes straight over only a short gap.
      if (h.duct && v.duct && past > 60) return
      const n = past
        ? crossed(
            plate.bodies,
            [x < h.from ? h.from : x > h.to ? h.to : x, y],
            [x, y < v.from ? v.from : y > v.to ? v.to : y]
          )
        : 0
      out.push({ h: i, v: k, x, y, cost: TURN + 4 * past + CROSS * n })
    })
  })
  return out
}

interface Route {
  start: Access
  end: Access
  joints: Joint[]
}

/** The cheapest way from one end to the other (Dijkstra over the joints,
 * each once on its level channel and once on its upright one). */
function routeOf(
  channels: readonly Channel[],
  joints: readonly Joint[],
  from: readonly Access[],
  to: readonly Access[]
): Route {
  let best = Infinity
  let route: Route = { start: from[0], end: to[0], joints: [] }
  for (const a of from)
    for (const b of to) {
      if (a.channel !== b.channel) continue
      const cost =
        a.cost + b.cost + Math.abs(a.at - b.at) * channels[a.channel].cost
      if (cost < best) [best, route] = [cost, { start: a, end: b, joints: [] }]
    }
  const nodes = joints.flatMap((j) => [
    { j, channel: j.h, at: j.x },
    { j, channel: j.v, at: j.y },
  ])
  const dist = nodes.map((n) => {
    const a = from[n.channel]
    return a.cost + Math.abs(a.at - n.at) * channels[n.channel].cost
  })
  const back: number[] = nodes.map(() => -1)
  const done = nodes.map(() => false)
  for (;;) {
    let k = -1
    for (let i = 0; i < nodes.length; i++)
      if (!done[i] && dist[i] < best && (k < 0 || dist[i] < dist[k])) k = i
    if (k < 0) return route
    done[k] = true
    const n = nodes[k]
    // Round the corner.
    const o = k ^ 1
    if (dist[k] + n.j.cost < dist[o] && !done[o]) {
      dist[o] = dist[k] + n.j.cost
      back[o] = k
    }
    // On along the channel, once it has turned into it.
    if (back[k] !== o) continue
    const own = channels[n.channel].cost
    const b = to[n.channel]
    const total = dist[k] + Math.abs(b.at - n.at) * own + b.cost
    if (total < best) {
      best = total
      const way: Joint[] = []
      let i = k
      while (back[i] >= 0) {
        if (back[i] === (i ^ 1)) way.unshift(nodes[i].j)
        i = back[i]
      }
      route = { start: from[nodes[i].channel], end: b, joints: way }
    }
    nodes.forEach((m, i) => {
      if (done[i] || i === k || m.channel !== n.channel) return
      const d = dist[k] + Math.abs(m.at - n.at) * own
      if (d < dist[i]) [dist[i], back[i]] = [d, k]
    })
  }
}

// ── where each one lies ──────────────────────────────────────────────────

/** How far a cable comes straight out of a port before it turns. */
const STUB = 14

/**
 * Every way as points from its `a` to its `b`, its corners bent. The cables
 * in a channel lie side by side in layers, each at one place all along it
 * (tray-lay `layCables`), and go through a slot of a duct's wall each while
 * there are enough.
 */
export function layCabinet(
  plate: PlateToLay,
  ways: readonly CabinetWay[]
): Map<string, P3[]> {
  const channels = channelsOf(plate)
  const joints = jointsOf(plate, channels)
  const routes = ways.map((w) =>
    routeOf(
      channels,
      joints,
      accessOf(plate, channels, w.a),
      accessOf(plate, channels, w.b)
    )
  )

  // Who lies in which channel, and which way it leaves at both ends.
  const inside = channels.map(() => new Map<string, LayCable>())
  ways.forEach((w, i) => {
    const { start, end, joints: via } = routes[i]
    const stops = [start.channel, ...via.map((j, k) => turn(routes[i], k, j))]
    stops.forEach((channel, k) => {
      const c = channels[channel]
      const at = (j: Joint) => (c.dir === "h" ? j.x : j.y)
      const other = (j: Joint) => (c.dir === "h" ? j.y : j.x)
      const p = k ? at(via[k - 1]) : start.at
      const q = k < via.length ? at(via[k]) : end.at
      // Towards smaller y (x) is the left side here.
      const leaves = (e: LayEnd) =>
        Math.sign(mid(c) - e.at[c.dir === "h" ? 1 : 0])
      const from = k
        ? Math.sign(
            other(via[k - 1]) -
              (k > 1 ? other(via[k - 2]) : w.a.at[c.dir === "h" ? 1 : 0])
          )
        : leaves(w.a)
      const to =
        k < via.length
          ? Math.sign(
              other(via[k]) -
                (k + 1 < via.length
                  ? other(via[k + 1])
                  : w.b.at[c.dir === "h" ? 1 : 0])
            )
          : leaves(w.b)
      const side = from + to
      inside[channel].set(w.id, {
        id: w.id,
        dia: w.dia / 1000,
        medium: w.medium,
        side: side > 0 ? 1 : side < 0 ? -1 : 0,
        key: w.id,
        ride: Math.abs(q - p) / 1000,
      })
    })
  })
  const places = channels.map((c, i) => {
    const cables = [...inside[i].values()]
    const width = c.hi - c.lo
    const laid = layCables(cables, width / 1000, c.high / 1000)
    const out = new Map<string, { across: number; f: number }>()
    const loose = cables.filter((x) => laid.places.get(x.id)?.bundled)
    for (const { id, dia } of cables) {
      const p = laid.places.get(id)!
      let [u, v] = [p.u * 1000, p.v * 1000]
      if (p.bundled) {
        // Too many for it: they lie in a heap on top.
        const n = loose.findIndex((x) => x.id === id)
        u = Math.sin(n * 2.4) * width * 0.4
        v = c.high - dia * 500 + (Math.floor(n / 5) % 4) * dia * 1000
      }
      out.set(id, { across: mid(c) - u, f: c.floor + v })
    }
    return out
  })

  // A place along the channel for each that goes in or out of it there.
  const taken = new Set<string>()
  const placeAt = (channel: number, at: number, side: number, dia: number) => {
    const c = channels[channel]
    const { duct } = c
    const slots = duct?.slotted ? SLOT_PITCH_MM : dia * 1.15
    const origin = duct?.slotted ? c.from + SLOT_PITCH_MM / 2 : 0
    const near = Math.round((at - origin) / slots)
    const inReach = (x: number) =>
      !duct || at < c.from || at > c.to || (x > c.from && x < c.to)
    for (let k = 0; k <= 8; k++)
      for (const s of k ? [near + k, near - k] : [near]) {
        const x = origin + s * slots
        const key = `${channel}|${side}|${s}`
        if (taken.has(key) || !inReach(x)) continue
        taken.add(key)
        return x
      }
    return origin + near * slots
  }

  const out = new Map<string, P3[]>()
  ways.forEach((w, i) => {
    const route = routes[i]
    const via = route.joints
    const chan = [route.start.channel, ...via.map((j, k) => turn(route, k, j))]
    const lane = chan.map((c) => places[c].get(w.id)!)
    const head = access(w.a, route.start, lane[0])
    const tail = access(w.b, route.end, lane[lane.length - 1])
    const pts: P3[] = [...head]
    via.forEach((_, k) => {
      const level = channels[chan[k]].dir === "h"
      const [h, v] = level ? [lane[k], lane[k + 1]] : [lane[k + 1], lane[k]]
      pts.push([v.across, h.across, lane[k].f])
      // Its depth changes as it turns, not with a step.
      if (Math.abs(lane[k].f - lane[k + 1].f) > 0.5)
        pts.push([v.across, h.across, lane[k + 1].f])
    })
    pts.push(...tail.reverse())
    out.set(w.id, roundCorners(tidy(pts), w.bend, 0, Math.PI / 12))

    function access(end: LayEnd, a: Access, l: { across: number; f: number }) {
      const c = channels[a.channel]
      const level = c.dir === "h"
      const put = (along: number, across: number, f: number): P3 =>
        level ? [along, across, f] : [across, along, f]
      const first: P3[] = [end.at]
      let [x, y, f] = end.at
      if (end.kind === "entry") {
        // Straight through the wall.
        const step = 14
        if (end.side === "top") y += step
        else if (end.side === "bottom") y -= step
        else if (end.side === "left") x += step
        else if (end.side === "right") x -= step
        else f += PLATE_STANDOFF_M * 1000 + PLATE_T_M * 1000 + step
        first.push([x, y, f])
      } else {
        if (end.lead) first.push(end.lead)
        else first.push([x, y, f + STUB])
        ;[x, y, f] = first[1]
      }
      if (a.over) f = Math.max(f, plate.front + STUB)
      const across = level ? y : x
      const along = level ? x : y
      const side = across < c.lo ? -1 : across > c.hi ? 1 : 0
      const at = placeAt(a.channel, along, side, w.dia)
      if (!side) return [...first, put(at, l.across, f), put(at, l.across, l.f)]
      const edge = side < 0 ? c.lo : c.hi
      // Down to its depth between the device and the duct.
      const body = end.kind === "port" ? end.body : undefined
      const from = body
        ? level
          ? side < 0
            ? body.y + body.height
            : body.y
          : side < 0
            ? body.x + body.width
            : body.x
        : across
      const gap = Math.max(0, (edge - from) * -side)
      const turnAt = edge + side * Math.min(gap / 2, 12)
      return [
        ...first,
        put(at, turnAt, f),
        put(at, turnAt, l.f),
        put(at, l.across, l.f),
      ]
    }
  })
  return out
}

/** The channel a route turns into at its `k`-th joint. */
function turn(route: Route, k: number, j: Joint): number {
  let now = route.start.channel
  for (let i = 0; i <= k; i++) {
    const at = i === k ? j : route.joints[i]
    now = now === at.h ? at.v : at.h
  }
  return now
}

/** Without the points that lie on each other. */
function tidy(points: readonly P3[]): P3[] {
  return points.filter(
    (p, i) =>
      !i ||
      Math.hypot(
        p[0] - points[i - 1][0],
        p[1] - points[i - 1][1],
        p[2] - points[i - 1][2]
      ) > 0.4
  )
}

// ── the cable holes ──────────────────────────────────────────────────────

export interface OuterBox {
  width: number
  height: number
  depth: number
}
export type HolePlace = Pick<
  CabinetHole,
  "id" | "side" | "shape" | "along_mm" | "across_mm" | "width_mm" | "height_mm"
>

/** From the cabinet's back to the face of its plate, mm. */
export const PLATE_OFF_MM =
  (CABINET_WALL_M + PLATE_STANDOFF_M + PLATE_T_M) * 1000

/** A hole's middle on the outside of the box, in the cabinet's own frame (m:
 * facing it, left is +x, up +y, and out of the front −z), which way is out,
 * and the ways its two sizes run. */
export function holeFrameM(
  hole: Pick<HolePlace, "side" | "along_mm" | "across_mm">,
  box: OuterBox
): { at: P3; out: P3; u: P3; v: P3 } {
  const [along, across] = [hole.along_mm / 1000, hole.across_mm / 1000]
  const [x, back] = [box.width / 2 - along, box.depth / 2]
  switch (hole.side) {
    case "top":
      return {
        at: [x, box.height, back - across],
        out: [0, 1, 0],
        u: [-1, 0, 0],
        v: [0, 0, -1],
      }
    case "bottom":
      return {
        at: [x, 0, back - across],
        out: [0, -1, 0],
        u: [-1, 0, 0],
        v: [0, 0, -1],
      }
    case "left":
      return {
        at: [box.width / 2, box.height - along, back - across],
        out: [1, 0, 0],
        u: [0, -1, 0],
        v: [0, 0, -1],
      }
    case "right":
      return {
        at: [-box.width / 2, box.height - along, back - across],
        out: [-1, 0, 0],
        u: [0, -1, 0],
        v: [0, 0, -1],
      }
    case "rear":
      return {
        at: [x, box.height - across, back],
        out: [0, 0, 1],
        u: [-1, 0, 0],
        v: [0, -1, 0],
      }
  }
}

/** Where a cable comes into a cabinet: on its outside, in its own frame (m). */
export interface CabinetEntry {
  side: CabinetHoleSide
  hole: string | null
  at: P3
  out: P3
  /** It comes from over the cabinet, from under its floor, or neither. */
  from: "over" | "under" | "beside"
}

/** A cable that wants in: how thick it is (m), and where it comes from, in
 * the cabinet's frame (m). */
export interface EntryWanted {
  id: string
  dia: number
  toward: P3
}

const RUBBER_M = 0.003

/**
 * Each cable through the hole nearest to where it comes from, side by side
 * with the others in it. Without holes they come through the top, or the
 * bottom for what comes from under the floor.
 */
export function cabinetEntries(
  holes: readonly HolePlace[],
  box: OuterBox,
  wanted: readonly EntryWanted[]
): Map<string, CabinetEntry> {
  const frames = holes.map((h) => ({ h, ...holeFrameM(h, box) }))
  const by = new Map<string, EntryWanted[]>()
  for (const w of wanted) {
    let best: { key: string; d: number } | null = null
    for (const { h, at, out } of frames) {
      const to: P3 = [
        w.toward[0] - at[0],
        w.toward[1] - at[1],
        w.toward[2] - at[2],
      ]
      const far = Math.hypot(...to)
      // One that looks the other way is a way round.
      const facing = to[0] * out[0] + to[1] * out[1] + to[2] * out[2]
      const d = far + (facing < 0 ? 0.4 : 0)
      if (!best || d < best.d - 1e-6) best = { key: h.id, d }
    }
    const key = best?.key ?? (w.toward[1] < 0 ? "bottom" : "top")
    by.set(key, [...(by.get(key) ?? []), w])
  }
  const out = new Map<string, CabinetEntry>()
  for (const [key, list] of by) {
    const own = frames.find((f) => f.h.id === key)
    const side = own?.h.side ?? (key as "top" | "bottom")
    const frame =
      own ??
      holeFrameM(
        {
          side,
          along_mm: box.width * 500,
          across_mm: box.depth * 500,
        },
        box
      )
    const round = own?.h.shape === "round"
    const w = own ? own.h.width_mm / 1000 : Math.min(0.3, box.width * 0.6)
    const h = own
      ? round
        ? w
        : (own.h.height_mm ?? own.h.width_mm) / 1000
      : Math.min(0.05, box.depth * 0.3)
    const pitch = Math.max(...list.map((c) => c.dia)) * 1.08
    const spots = spotsIn(
      w - 2 * RUBBER_M - pitch,
      h - 2 * RUBBER_M - pitch,
      round,
      pitch,
      list.length
    )
    list.forEach((c, i) => {
      const [a, b] = spots[i]
      out.set(c.id, {
        side,
        hole: own?.h.id ?? null,
        out: frame.out,
        from:
          c.toward[1] > box.height
            ? "over"
            : c.toward[1] < 0
              ? "under"
              : "beside",
        at: [0, 1, 2].map(
          (k) => frame.at[k] + frame.u[k] * a + frame.v[k] * b
        ) as P3,
      })
    })
  }
  return out
}

/** `n` places in an opening, from its middle out; closer together when it is
 * too small for them. `w` and `h` are what their middles may use. */
function spotsIn(
  w: number,
  h: number,
  round: boolean,
  pitch: number,
  n: number
): [number, number][] {
  const [hw, hh] = [Math.max(0, w / 2), Math.max(0, h / 2)]
  for (let p = pitch; p > pitch / 20; p *= 0.8) {
    const out: [number, number][] = []
    const rows = Math.floor(hh / (p * 0.866))
    for (let r = -rows; r <= rows; r++) {
      const off = r % 2 ? p / 2 : 0
      const cols = Math.ceil(hw / p) + 1
      for (let c = -cols; c <= cols; c++) {
        const [x, y] = [c * p + off, r * p * 0.866]
        if (Math.abs(x) > hw + 1e-9) continue
        if (round && Math.hypot(x, y) > hw + 1e-9) continue
        out.push([x, y])
      }
    }
    if (out.length >= n)
      return out
        .sort(
          (a, b) =>
            Math.hypot(...a) - Math.hypot(...b) || a[1] - b[1] || a[0] - b[0]
        )
        .slice(0, n)
  }
  return Array.from({ length: n }, () => [0, 0])
}

/** An entry on the plate: its place in plate millimetres. */
export function entryOnPlate(
  entry: CabinetEntry,
  box: OuterBox,
  plate: { width: number; height: number }
): LayEnd {
  const [x, y, z] = entry.at
  return {
    kind: "entry",
    side: entry.side,
    at: [
      (box.width / 2 - x) * 1000 - (box.width * 1000 - plate.width) / 2,
      (box.height - y) * 1000 - (box.height * 1000 - plate.height) / 2,
      (box.depth / 2 - z) * 1000 - PLATE_OFF_MM,
    ],
  }
}

/** The fingers of one wall of a slotted duct: from and to along it, mm. The
 * slots lie at the pitch's middles, so a finger stands on every step. */
export function ductFingers(
  length: number,
  skip: readonly (readonly [number, number])[] = []
): [number, number][] {
  const half = (SLOT_PITCH_MM - SLOT_MM) / 2
  const out: [number, number][] = []
  for (let k = 0; k * SLOT_PITCH_MM - half < length - 0.5; k++) {
    const at = k * SLOT_PITCH_MM
    const a = Math.max(0, at - half)
    const b = Math.min(length, at + half)
    if (!skip.some(([s, e]) => b > s + 0.1 && a < e - 0.1)) out.push([a, b])
  }
  return out
}
