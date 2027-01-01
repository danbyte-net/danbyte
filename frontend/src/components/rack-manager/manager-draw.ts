import {
  PANEL_MM,
  bundlesOf,
  endsIn,
  openingOf,
  wayOutOf,
} from "./manager-edit"
import type { End, ManagerCables, ManagerDraft, WayOut } from "./manager-edit"

/**
 * The drawing of a cable manager from its front (px): the ports over and
 * under it, and each cable as a line from its port through an opening, along
 * the manager, and out. Pure; `manager-view.tsx` draws it.
 */

export type Point = [number, number]
type Side = "top" | "bottom"

export interface DrawnPort {
  cable: string
  x: number
  y: number
  label: string
}

export interface DrawnCable {
  id: string
  points: Point[]
  /** From the side it left by back to its other port. */
  back: Point[]
  /** Where it goes in, by end, and where it leaves. */
  ins: Partial<Record<End, Point>>
  out: Point | null
}

export interface Drawing {
  width: number
  height: number
  /** The manager. */
  box: { x: number; y: number; w: number; h: number }
  gaps: { name: string; side: Side; x: number; w: number; y: number }[]
  /** Where cables leave. */
  zones: { out: WayOut; x: number; y: number; w: number; h: number }[]
  ports: DrawnPort[]
  /** The names of the devices over and under it. */
  devices: { side: Side; y: number; text: string }[]
  cables: DrawnCable[]
  /** The straps around bundles on their way out. */
  straps: {
    out: WayOut
    bundle: number
    name: string
    x: number
    y0: number
    y1: number
  }[]
  /** How wide a cable is drawn. */
  stroke: number
}

/** Beside the manager, for the ways out. */
const ASIDE = 110
const PORT = 16
/** Between the ports and the manager. */
const AIR = 46
const NAME = 22
const UNIT_MM = 44.45
const LANE = 11

interface Run {
  id: string
  /** The places it goes in, with its port. */
  ins: { end: End; side: Side; x: number; port: Point | null }[]
  out: WayOut | ""
  from: number
  to: number
}

export function drawingOf(
  m: ManagerCables,
  d: ManagerDraft,
  width: number
): Drawing {
  const w = Math.max(width - 2 * ASIDE, 200)
  const scale = w / PANEL_MM
  const X = (mm: number) => width / 2 + mm * scale
  const gapOf = new Map(m.openings.map((o) => [o.name, o]))

  // The ports: two over each other where a device has two rows of them.
  const placed: Record<Side, { key: string; x: number; row: number }[]> = {
    top: [],
    bottom: [],
  }
  const seen = m.cables.flatMap((c) =>
    c.ends.filter((e) => !e.behind).map((e) => ({ c, e }))
  )
  for (const side of ["top", "bottom"] as const) {
    const here = seen.filter((p) => p.e.side === side)
    const loose = here.filter((p) => p.e.x_mm === null)
    for (const { c, e } of here) {
      const n = loose.findIndex((p) => p.c === c && p.e === e)
      const x = X(e.x_mm ?? ((n + 0.5) / loose.length - 0.5) * 0.9 * PANEL_MM)
      const near = placed[side].filter((p) => Math.abs(p.x - x) < PORT)
      let row = 0
      while (near.some((p) => p.row === row)) row++
      placed[side].push({ key: `${c.id} ${e.end}`, x, row })
    }
  }
  const rows = (side: Side) =>
    Math.max(0, ...placed[side].map((p) => p.row + 1)) * (PORT + 3)
  const above = placed.top.length ? NAME + rows("top") + AIR : 32
  // Under a brush stands how full it is.
  const below = placed.bottom.length ? NAME + rows("bottom") + AIR : 32
  const portAt = new Map<string, Point>()
  const runs: Run[] = []

  // The lanes along the manager come first: they say how high it must be.
  for (const c of m.cables) {
    const out = wayOutOf(c, d)
    const ins: Run["ins"] = []
    for (const e of endsIn(c, d)) {
      if (e.behind) continue
      const p = placed[e.side].find((q) => q.key === `${c.id} ${e.end}`)
      const gap = gapOf.get(openingOf(c, e, d) ?? "")
      const x = gap ? X(gap.x_mm) : (p?.x ?? width / 2)
      ins.push({ end: e.end, side: e.side, x, port: p ? [p.x, p.row] : null })
    }
    runs.push({ id: c.id, ins, out, from: 0, to: 0 })
  }

  // Cables in one opening lie side by side, in the order of their ports.
  const stroke = Math.min(
    6,
    Math.max(
      2.5,
      0.55 * scale * Math.max(3, ...m.cables.map((c) => c.diameter_mm))
    )
  )
  const together = new Map<string, Run["ins"][number][]>()
  for (const r of runs)
    for (const i of r.ins) {
      const key = `${i.side} ${Math.round(i.x)}`
      together.set(key, [...(together.get(key) ?? []), i])
    }
  for (const list of together.values()) {
    list.sort((a, b) => (a.port?.[0] ?? a.x) - (b.port?.[0] ?? b.x))
    const gap = m.openings.find((o) => Math.abs(X(o.x_mm) - list[0].x) < 1)
    const room = (gap ? gap.width_mm * scale : PORT) - stroke
    const step = Math.min(stroke + 2, room / Math.max(1, list.length - 1))
    list.forEach((i, n) => {
      i.x += (n - (list.length - 1) / 2) * step
    })
  }

  for (const r of runs) {
    const xs = r.ins.map((i) => i.x)
    r.from = xs.length ? xs[0] : width / 2
    r.to =
      r.out === "left"
        ? 0
        : r.out === "right"
          ? width
          : r.out === "rear"
            ? r.from
            : xs.length
              ? xs[xs.length - 1]
              : width / 2
  }

  // Lanes: the cable that turns off last lies innermost, so those that go
  // the same way never cross.
  const flat = runs.filter((r) => Math.abs(r.to - r.from) > 1)
  const order = new Map<string, number>()
  for (const way of ["left", "right", "rear"] as const)
    for (const b of bundlesOf(m, d, way))
      for (const id of b.cables) order.set(id, b.number)
  flat.sort((a, b) => {
    const [p, q] = [Math.sign(a.to - a.from), Math.sign(b.to - b.from)]
    return (
      p - q ||
      (order.get(b.id) ?? 0) - (order.get(a.id) ?? 0) ||
      p * (a.from - b.from)
    )
  })
  const lanes: { lo: number; hi: number; lane: number }[] = []
  const laneOf = new Map<string, number>()
  for (const r of flat) {
    const lo = Math.min(r.from, r.to) - stroke
    const hi = Math.max(r.from, r.to) + stroke
    const lane =
      1 +
      Math.max(
        -1,
        ...lanes.filter((l) => l.lo < hi && l.hi > lo).map((l) => l.lane)
      )
    lanes.push({ lo, hi, lane })
    laneOf.set(r.id, lane)
  }
  const many = Math.max(1, ...lanes.map((l) => l.lane + 1))
  const h = Math.max(m.u_height * UNIT_MM * scale, 70)
  const box = { x: width / 2 - w / 2, y: above, w, h }
  const rear = m.ways_out.find((o) => o.way_out === "rear")
  const hole = {
    w: Math.min(0.9 * w, (rear?.width_mm ?? 0) * scale),
    h: Math.min(0.7 * h, Math.max(16, (rear?.height_mm ?? 0) * scale)),
  }
  const pitch = Math.min(LANE, (h - 36) / many)
  const laneY = (lane: number) =>
    box.y + h / 2 + ((many - 1) / 2 - lane) * pitch

  const portY = (side: Side, row: number) =>
    side === "top"
      ? box.y - AIR - PORT / 2 - row * (PORT + 3)
      : box.y + h + AIR + PORT / 2 + row * (PORT + 3)
  for (const side of ["top", "bottom"] as const)
    for (const p of placed[side]) portAt.set(p.key, [p.x, portY(side, p.row)])

  const cables = runs.map((r): DrawnCable => {
    const points: Point[] = []
    const ins: DrawnCable["ins"] = {}
    const y = laneY(laneOf.get(r.id) ?? (many - 1) / 2)
    r.ins.forEach((i, n) => {
      const edge = i.side === "top" ? box.y : box.y + h
      const away = i.side === "top" ? -1 : 1
      const port = portAt.get(`${r.id} ${i.end}`)
      const way: Point[] = []
      if (port)
        way.push(
          port,
          [port[0], edge + away * AIR * 0.72],
          [i.x, edge + away * AIR * 0.28]
        )
      way.push([i.x, edge], [i.x, y])
      ins[i.end] = [i.x, edge]
      points.push(...(n ? way.reverse() : way))
    })
    let out: Point | null = null
    if (r.out === "rear") {
      const half = hole.w / 2 - stroke
      const x = Math.min(half, Math.max(-half, r.from - width / 2))
      out = [width / 2 + x, box.y + h / 2]
    } else if (r.out) out = [r.out === "left" ? 14 : width - 14, y]
    if (out && r.out === "rear") points.pop()
    if (out) points.push(out)
    return { id: r.id, points: thin(points), back: [], ins, out }
  })
  // One that left by a side and goes to a port here comes in from there,
  // between the manager and the ports.
  const coming = m.cables.flatMap((c) => {
    const out = wayOutOf(c, d)
    if (out !== "left" && out !== "right") return []
    const inside = endsIn(c, d)
    const e = c.ends.find((x) => !x.behind && !inside.includes(x))
    const port = e && portAt.get(`${c.id} ${e.end}`)
    return port ? [{ id: c.id, out, side: e.side, port }] : []
  })
  for (const out of ["left", "right"] as const)
    for (const side of ["top", "bottom"] as const) {
      const list = coming
        .filter((c) => c.out === out && c.side === side)
        // The farthest port next to the manager, so that none cross.
        .sort((a, b) => (a.port[0] - b.port[0]) * (out === "left" ? -1 : 1))
      const step = Math.min(stroke + 3, (AIR - 16) / Math.max(1, list.length))
      list.forEach((c, n) => {
        const edge = side === "top" ? box.y : box.y + h
        const y = edge + (side === "top" ? -1 : 1) * (12 + n * step)
        const drawn = cables.find((x) => x.id === c.id)
        if (drawn)
          drawn.back = [
            [out === "left" ? 14 : width - 14, y],
            [c.port[0], y],
            c.port,
          ]
      })
    }

  const byId = new Map(cables.map((c) => [c.id, c]))
  const straps: Drawing["straps"] = []
  for (const out of ["left", "right"] as const)
    for (const b of bundlesOf(m, d, out)) {
      const ys = b.cables.flatMap((c) => byId.get(c)?.out?.[1] ?? [])
      if (ys.length < 2 && !b.name) continue
      if (!ys.length) continue
      straps.push({
        out,
        bundle: b.number,
        name: b.name,
        x: out === "left" ? ASIDE * 0.55 : width - ASIDE * 0.55,
        y0: Math.min(...ys) - stroke,
        y1: Math.max(...ys) + stroke,
      })
    }

  const names = (side: Side) =>
    [...new Set(seen.filter((p) => p.e.side === side).map((p) => p.e.device))]
      .filter(Boolean)
      .join(", ")
  const zones: Drawing["zones"] = m.ways_out.map(({ way_out: out }) =>
    out === "rear"
      ? {
          out,
          x: width / 2 - hole.w / 2,
          y: box.y + h / 2 - hole.h / 2,
          ...hole,
        }
      : {
          out,
          x: out === "left" ? 0 : width - ASIDE + 6,
          y: box.y,
          w: ASIDE - 6,
          h,
        }
  )
  return {
    width,
    height: above + h + below,
    box,
    gaps: m.openings.map((o) => ({
      name: o.name,
      side: o.side,
      x: X(o.x_mm),
      w: o.width_mm * scale,
      y: o.side === "top" ? box.y : box.y + h,
    })),
    zones,
    ports: seen.flatMap(({ c, e }) => {
      const at = portAt.get(`${c.id} ${e.end}`)
      return at
        ? [{ cable: c.id, x: at[0], y: at[1], label: shortPort(e.port) }]
        : []
    }),
    devices: (["top", "bottom"] as const).flatMap((side) =>
      names(side)
        ? [
            {
              side,
              y: side === "top" ? 14 : above + h + below - 8,
              text: names(side),
            },
          ]
        : []
    ),
    cables,
    straps,
    stroke,
  }
}

/** The number a port is known by on its faceplate: 13 of Gi1/0/13. */
const shortPort = (port: string) => /\d{1,3}$/.exec(port)?.[0] ?? ""

/** Without points that lie on each other. */
const thin = (points: readonly Point[]) =>
  points.filter(
    (p, i) =>
      !i || Math.hypot(p[0] - points[i - 1][0], p[1] - points[i - 1][1]) > 0.5
  )

/** A line through the points with its corners rounded, for a `<path>`. */
export function pathOf(points: readonly Point[], r = 9): string {
  if (!points.length) return ""
  const f = (n: number) => Math.round(n * 10) / 10
  let d = `M${f(points[0][0])} ${f(points[0][1])}`
  for (let i = 1; i < points.length - 1; i++) {
    const [a, b, c] = [points[i - 1], points[i], points[i + 1]]
    const [p, q] = [
      Math.hypot(a[0] - b[0], a[1] - b[1]),
      Math.hypot(c[0] - b[0], c[1] - b[1]),
    ]
    const [s, t] = [Math.min(r, p / 2) / p, Math.min(r, q / 2) / q]
    d +=
      `L${f(b[0] + (a[0] - b[0]) * s)} ${f(b[1] + (a[1] - b[1]) * s)}` +
      `Q${f(b[0])} ${f(b[1])} ${f(b[0] + (c[0] - b[0]) * t)} ${f(b[1] + (c[1] - b[1]) * t)}`
  }
  const end = points[points.length - 1]
  return points.length > 1 ? `${d}L${f(end[0])} ${f(end[1])}` : d
}

export type Target =
  | { kind: "opening"; name: string }
  /** `bundle`: that one as a whole. */
  | { kind: "out"; out: WayOut; bundle?: { out: WayOut; number: number } }

/** How far to pull a cable sideways to lead it out there (px). */
const PULL = 36

/** Where a cable being dragged goes, of what it may use: the side it is
 * pulled towards, or the opening or brush under the pointer. `from`: where
 * it was taken, and the way it leaves. */
export function targetAt(
  drawing: Drawing,
  x: number,
  y: number,
  may: { sides: ReadonlySet<Side>; outs: ReadonlySet<WayOut> },
  from: { x: number; out: WayOut | "" }
): Target | null {
  const { box, gaps, zones } = drawing
  if (y < box.y - 2 * AIR || y > box.y + box.h + 2 * AIR) return null
  const zone = zones.find(
    (z) =>
      may.outs.has(z.out) &&
      x >= z.x &&
      x <= z.x + z.w &&
      (z.out !== "rear" || (from.out !== "rear" && y >= z.y && y <= z.y + z.h))
  )
  if (zone) return { kind: "out", out: zone.out }
  // Near the edge with its openings it takes one; elsewhere it is pulled.
  const reach = Math.max(0.25 * box.h, 20)
  const near = gaps
    .filter((g) => may.sides.has(g.side))
    .filter((g) =>
      g.side === "top" ? y < box.y + reach : y > box.y + box.h - reach
    )
    .map((g) => ({ g, d: Math.abs(g.x - x) }))
    .sort((a, b) => a.d - b.d)
    .at(0)
  if (near && near.d < 60) return { kind: "opening", name: near.g.name }
  const side = x < from.x ? "left" : "right"
  return Math.abs(x - from.x) >= PULL && may.outs.has(side)
    ? { kind: "out", out: side }
    : null
}
