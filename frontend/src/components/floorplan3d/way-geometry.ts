/**
 * Cable ways in 3D (docs/dcim/racks.md → Cable ways → In 3D): where a
 * cable runs through its rack's managers, entries and 0U channels, the
 * lanes cables sharing a manager take inside it, the bundle a manager's
 * cables make from afar, and its indicative fill. Pure - the rack's ways
 * layer (cable-ways-3d) and the room's runs (cable-trace-3d) draw from it.
 *
 * The server places every pathway in the rack's own millimetres
 * (api.rack_pathways.Room): `x` right of the centre seen from the front,
 * `y` behind the front, `z` above the floor. The rack group's frame is
 * metres with +x to the left seen from the front, y up and the front plane
 * on −Z (rack-mesh), so `rackLocal` turns one into the other.
 */
import { PANEL_MM } from "@/lib/faceplate-geometry"

import { byAge, idHash } from "./cable-loops"
import { mm, rackBaseM, rackFootprintM } from "./world"
import type { SceneRack, Tier } from "./world"

export type Vec3 = [number, number, number]

/** A vertical or horizontal manager's place (mm): its outer box, the
 * centre of its inner cross-section, its wall, where cables enter it
 * (spec §14 v1.16 `danbyte_open`) and its finger pitch. */
export interface ManagerGeo {
  x0: number
  x1: number
  y0: number
  y1: number
  z0: number
  z1: number
  cx: number
  cy: number
  wall: number
  open: "front" | "rear" | "inner" | "outer" | "ends"
  pitch_mm: number | null
}

/** An entry's opening (mm): its centre on the roof, floor or panel. */
export interface EntryGeo {
  x: number
  y: number
  z: number
  w: number
  d: number
}

/** A 0U channel's line (mm). */
export interface ChannelGeo {
  x: number
  y: number
  z0: number
  z1: number
}

/** One shown pathway of a rack as the scene carries it (api.scene_geo
 * pathways_geo). */
export interface ScenePathway {
  key: string
  id: string | null
  /** From the rack's kit (its model draws it), the frame's defaults, its
   * type or the rack itself. */
  source: "kit" | "default" | "type" | "manual"
  kind: "vertical" | "horizontal" | "entry" | "channel"
  subkind: string
  side: "left" | "right" | ""
  face: "front" | "rear" | "full" | ""
  surface: "top" | "bottom" | "side" | ""
  u_from: number | null
  u_to: number | null
  inner_w_mm: number | null
  inner_d_mm: number | null
  fill_limit_pct: number
  label: string
  addon: boolean
  geo: ManagerGeo | EntryGeo | ChannelGeo
  /** A manager's lid, when its model has one. */
  lid?: "auto" | "on" | "off" | ""
  has_lid?: boolean
  /** A horizontal manager: its part (SceneRack.managers), or the device in
   * the rack it is. */
  part?: string | null
  device?: string | null
}

/** One end of a way in its rack: the device and port it starts or ends at. */
export interface SceneWayEnd {
  end: "A" | "B"
  device: string
  port: string
  kind: string
}

/** A cable between two ports of one rack (api.scene_geo cords_geo), with a
 * way recorded or not. */
export interface SceneCord {
  cable_id: string
  numid: number | null
  label: string
  color: string
  type: string
  outer_diameter_mm: number | null
  /** The cable's own smallest bend, else its type's (mm). */
  min_bend_mm?: number | null
  /** Its A end, then its B end. */
  ends: SceneWayEnd[]
}

/** A stored cable way through a rack (api.scene_geo ways_geo). */
export interface SceneWay {
  id: string
  cable_id: string
  /** The cable's number; absent in older cached payloads. */
  numid?: number | null
  label: string
  color: string
  type: string
  outer_diameter_mm: number | null
  end: "A" | "B" | "AB"
  state: "recorded" | "proposed"
  source: "auto" | "manual"
  exit: "port" | "top" | "bottom" | "side" | ""
  hops: {
    key: string
    kind: string
    enter_u: number | null
    leave_u: number | null
    /** The opening of a manager chosen for an end, and the bundle. */
    openings?: Partial<Record<"A" | "B", string>>
    bundle?: string
  }[]
  length_mm: number | null
  ends: SceneWayEnd[]
}

export const isManager = (
  p: ScenePathway
): p is ScenePathway & { geo: ManagerGeo } =>
  p.kind === "vertical" || p.kind === "horizontal"

/** Rack millimetres → the rack group's frame (m), for a rack `depthM` deep. */
export function rackLocal(
  depthM: number,
  x: number,
  y: number,
  z: number
): Vec3 {
  return [-x / 1000, z / 1000, -depthM / 2 + y / 1000]
}

// ── cable sizes ─────────────────────────────────────────────────────────────

/** A cable's outer diameter (mm) when it records none: what its type is
 * like (Cat6 6.1 mm, a fibre zip cord 3 mm, a DAC 4.5 mm, a power cord
 * 8 mm). Indicative - phase 4's fill maths reads the cable's own. */
export function wayDiameterMm(
  type: string | null | undefined,
  outer?: number | null
): number {
  if (outer != null && outer > 0) return outer
  const t = (type ?? "").toLowerCase()
  if (t.includes("power")) return 8
  if (/smf|mmf|fib|os[12]|om[1-5]/.test(t)) return 3
  if (t.includes("aoc")) return 3
  if (t.includes("dac") || t.includes("twinax")) return 4.5
  if (t.includes("cat6a") || t.includes("cat7") || t.includes("cat8"))
    return 7.5
  if (t.includes("cat5")) return 5.5
  if (t.includes("stack")) return 6
  return 6.1
}

// ── lanes in a manager ──────────────────────────────────────────────────────

/** A cable's lane in a manager: its offset from the inner centre (mm) -
 * `u` across (rack x), `v` front to back (rack y) - and `layer` > 0 when
 * the manager is fuller than its cross-section holds (lanes then repeat;
 * the fill overlay shows it red). */
export interface Lane {
  u: number
  v: number
  layer: number
}

/** Between two cables in a manager (mm). */
const LANE_GAP_MM = 0.4

/**
 * The lanes of the cables in one manager, each where it stays: a cable's
 * column along the wall away from the side cables come in by (`open`)
 * comes from its id, and it lies as close to that wall as the cables there
 * before it allow. The oldest cable is placed first, so a new one moves
 * none, and one taken out moves only those that had made way for it. A
 * full column sends it to the next one, a full manager to another layer.
 * Every lane lies inside the inner cross-section; no two lanes of one
 * layer overlap.
 */
export function managerLanes(
  innerW: number,
  innerD: number,
  open: ManagerGeo["open"],
  cables: readonly { id: string; dia: number; numid?: number | null }[]
): Map<string, Lane> {
  const out = new Map<string, Lane>()
  if (!cables.length) return out
  const w = Math.max(innerW, 1)
  const d = Math.max(innerD, 1)
  // Entering from a side: against the far side, columns front to back.
  const sideways = open === "inner" || open === "outer"
  const along = sideways ? d : w
  const deep = sideways ? w : d
  const layers: { at: { a: number; b: number; r: number }[]; full: number }[] =
    []
  for (const c of [...cables].sort(byAge)) {
    const r = c.dia / 2 + LANE_GAP_MM / 2
    const cols = Math.max(1, Math.floor(along / (2 * r)))
    const wish = idHash(c.id) % cols
    let placed: { a: number; b: number; layer: number } | null = null
    for (let layer = 0; !placed; layer++) {
      const l = (layers[layer] ??= { at: [], full: Infinity })
      if (l.at.length && c.dia >= l.full) continue
      for (let k = 0; k < cols && !placed; k++) {
        const a = -cols * r + r + ((wish + k) % cols) * 2 * r
        const b = lowest(l.at, a, r)
        if (b + r <= deep + 1e-6 || !l.at.length) placed = { a, b, layer }
      }
      if (placed) l.at.push({ a: placed.a, b: placed.b, r })
      else l.full = Math.min(l.full, c.dia)
    }
    // A layer past the first sits half a pitch over, so overfull reads.
    const shift = placed.layer % 2 ? r : 0
    const a = placed.a + (sideways ? 0 : shift)
    // From the wall opposite the open side, toward it.
    const wall = open === "rear" || open === "outer" ? -1 : 1
    const b = wall * (deep / 2 - placed.b) + (sideways ? shift : 0)
    const [u, v] = sideways ? [b, a] : [a, b]
    out.set(c.id, {
      u: clamp(u, -w / 2 + c.dia / 2, w / 2 - c.dia / 2),
      v: clamp(v, -d / 2 + c.dia / 2, d / 2 - c.dia / 2),
      layer: placed.layer,
    })
  }
  return out
}

/** How far from the wall a cable of radius `r` lies in column `a`: the
 * first place clear of the cables `at` there. */
function lowest(
  at: readonly { a: number; b: number; r: number }[],
  a: number,
  r: number
): number {
  const blocked: [number, number][] = []
  for (const p of at) {
    const s = (p.r + r) ** 2 - (p.a - a) ** 2
    if (s > 1e-6) blocked.push([p.b - Math.sqrt(s), p.b + Math.sqrt(s)])
  }
  blocked.sort((x, y) => x[0] - y[0])
  let b = r
  for (const [from, to] of blocked) if (b > from + 1e-6 && b < to - 1e-6) b = to
  return b
}

function clamp(v: number, lo: number, hi: number): number {
  return lo > hi ? (lo + hi) / 2 : Math.min(hi, Math.max(lo, v))
}

/** A manager's inner size (mm): its recorded one, else its box less its
 * walls. */
export function innerSize(p: ScenePathway & { geo: ManagerGeo }): {
  w: number
  d: number
} {
  const g = p.geo
  const wall = g.wall
  // A horizontal one's width is its height: the cables run along x.
  const across = p.kind === "horizontal" ? g.z1 - g.z0 : g.x1 - g.x0
  return {
    w: p.inner_w_mm ?? Math.max(1, across - 2 * wall),
    d: p.inner_d_mm ?? Math.max(1, g.y1 - g.y0 - 2 * wall),
  }
}

// ── a way's run ─────────────────────────────────────────────────────────────

/** A port's anchor in the rack's frame (m): the port and the end of its
 * stub out of the face (cable-trace-3d portLocal, or a cord's lead), and
 * how its cord is dressed (`dressAnchor`). */
export interface PortAnchor {
  p: Vec3
  stub: Vec3
  dress?: PortDress
}

/** How a cord leaves its port (rack frame, m): straight out along `n` by
 * `out` (the seated plug and a bend's clearance), then down to `lo` or up
 * to `hi` - just under the device's lowest port row, just over its top
 * one - and along that lane in front of the faceplate. `fan` is the
 * cord's place among the cords dressed off the same panel, `pitch` how
 * far apart they lie. */
export interface PortDress {
  n: Vec3
  out: number
  lo: number
  hi: number
  fan: number
  pitch: number
}

/** A cord's bend clearance past its plug (m). */
export const LEAD_CLEARANCE_M = 0.02
/** A seated plug's reach when its part is not known (m). */
export const PLUG_DEFAULT_M = 0.04
/** How many cords fan out in depth before the next row of them (and how
 * many places in all before they repeat). */
export const FAN_DEPTH = 4
export const FAN_SLOTS = 16

/** A port row's bottom and top (rack frame y, m) on a device's panel from
 * its markers (fractions, y down from the top, centres) - `box` is the
 * device's (world deviceBoxM). Null without markers. */
export function portRowsM(
  box: { y: number; h: number; boxH: number },
  marks: readonly { y: number; h: number }[]
): { lo: number; hi: number } | null {
  if (!marks.length) return null
  const bottom = Math.max(...marks.map((m) => m.y + m.h / 2))
  const top = Math.min(...marks.map((m) => m.y - m.h / 2))
  const at = (f: number) => box.y + box.h / 2 + (0.5 - f) * box.boxH
  return { lo: at(bottom), hi: at(top) }
}

/**
 * A port's anchor dressed like a patch cord: out along its stub's way
 * (the face's normal, or a cord's lead) by `plugM` and a bend clearance,
 * to lanes a cable's radius and a hair under `rows.lo` and over
 * `rows.hi` (the panel's port rows; without them, a centimetre and a half
 * either side of the port). `fan` and `diaMm` space the cords that share
 * the lane.
 */
export function dressAnchor(
  a: { p: Vec3; stub: Vec3 },
  opts: {
    plugM: number
    rows: { lo: number; hi: number } | null
    fan: number
    diaMm: number
  }
): PortAnchor {
  const d: Vec3 = [a.stub[0] - a.p[0], a.stub[1] - a.p[1], a.stub[2] - a.p[2]]
  const l = Math.hypot(d[0], d[1], d[2])
  const n: Vec3 = l > 1e-9 ? [d[0] / l, d[1] / l, d[2] / l] : [0, 0, -1]
  const r = opts.diaMm / 2000 + 0.003
  const y = a.p[1]
  const lo = Math.min((opts.rows?.lo ?? y - 0.012) - r, y - 0.008)
  const hi = Math.max((opts.rows?.hi ?? y + 0.012) + r, y + 0.008)
  return {
    p: a.p,
    stub: a.stub,
    dress: {
      n,
      out: opts.plugM + LEAD_CLEARANCE_M,
      lo,
      hi,
      fan: Math.max(0, opts.fan),
      pitch: (opts.diaMm + 1) / 1000,
    },
  }
}

/** The points from a port to its lane (port first): out along the normal,
 * then down (up) to the lane, both by the cord's place in the fan. An
 * undressed anchor: the port and its stub. */
export function leadOut(a: PortAnchor, side: "below" | "above"): Vec3[] {
  const d = a.dress
  if (!d) return [a.p, a.stub]
  const k = d.fan % FAN_SLOTS
  const depthK = k % FAN_DEPTH
  const rowK = Math.floor(k / FAN_DEPTH)
  const out = d.out + depthK * d.pitch
  const o: Vec3 = [
    a.p[0] + d.n[0] * out,
    a.p[1] + d.n[1] * out,
    a.p[2] + d.n[2] * out,
  ]
  // Never back up toward the rows: a tail already hanging below its lane
  // drops on from where it ends.
  const y =
    side === "below"
      ? Math.min(d.lo - rowK * d.pitch, o[1] - rowK * d.pitch)
      : Math.max(d.hi + rowK * d.pitch, o[1] + rowK * d.pitch)
  return [a.p, o, [o[0], y, o[2]]]
}

/** Which lane a dressed end takes toward `targetY`: over its top row when
 * the run goes up past it, else under its lowest. */
function sideToward(a: PortAnchor, targetY: number): "below" | "above" {
  // A cord whose tail already hangs down (or rises) keeps on that way: a
  // run never doubles back past its own plug.
  const ny = a.dress?.n[1] ?? 0
  if (ny < -0.05) return "below"
  if (ny > 0.05) return "above"
  return a.dress && targetY > a.dress.hi ? "above" : "below"
}

/**
 * Each cord's place in its panel's fan (`PortDress.fan`): the cords off
 * one panel (`group`), nearest their manager first (`dist`), then by
 * cable - so a cord from further along the row lies outside (or under)
 * the ones it passes, never through their drops.
 */
export function fanPlaces(
  items: readonly { key: string; group: string; dist: number }[]
): Map<string, number> {
  const by = new Map<string, { key: string; dist: number }[]>()
  for (const it of items) {
    let g = by.get(it.group)
    if (!g) by.set(it.group, (g = []))
    g.push(it)
  }
  const out = new Map<string, number>()
  for (const g of by.values()) {
    g.sort(
      (a, b) => a.dist - b.dist || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0)
    )
    g.forEach((it, i) => out.set(it.key, i))
  }
  return out
}

/** How far a way leaves its entry before the room's run takes over (m). */
export const ENTRY_OUT_M = 0.05
/** How far under the roof (or over the floor) a way crosses to its entry. */
export const UNDER_ROOF_M = 0.025

export interface WayRunInput {
  depthM: number
  /** The rack's height (its roof's top, m). */
  heightM: number
  /** Unit 1's bottom above the floor (m). */
  baseM: number
  /** The top of its top unit (m): a way crosses to a roof entry between
   * it and the roof. */
  topUnitM: number
  pathways: ReadonlyMap<string, ScenePathway>
  way: Pick<SceneWay, "cable_id" | "hops" | "exit">
  /** The cable's lane in each manager it runs in (`managerLanes`). */
  lanes: ReadonlyMap<string, ReadonlyMap<string, Lane>>
  /** The port the way starts at, and the far port of a way that ends at
   * one (both ends in this rack). */
  start: PortAnchor
  far?: PortAnchor | null
}

export interface WayRun {
  /** The run in the rack's frame (m), port to far port or out of the rack. */
  points: Vec3[]
  /** Where it leaves the rack - past its entry, or over the top of an open
   * frame's manager - for the room's run to carry on from (rack frame). */
  exit: Vec3 | null
  /** The managers it runs in, with the span (rack frame y, m) in each. */
  spans: { key: string; y0: number; y1: number; at: [number, number] }[]
}

/**
 * The run of one way through its rack: out of the port - a dressed one
 * (`dressAnchor`) straight out past its plug, then down (up) to a lane
 * under (over) the panel's port rows, in front of the faceplate - along
 * that lane to its first manager (through a horizontal manager at its unit
 * when the way names one), into its lane there, along the manager, then
 * to the far port the same way mirrored, or up (down) to the entry it
 * leaves by - under the roof (over the floor) to the opening, through it
 * and a little past. Runs square: every leg changes one or two axes,
 * beside the gear, not through it. A hop whose pathway the rack no longer
 * shows is skipped.
 */
export function wayRun(input: WayRunInput): WayRun {
  const { depthM, heightM, baseM, topUnitM, pathways, way, lanes, start, far } =
    input
  const L = (x: number, y: number, z: number) => rackLocal(depthM, x, y, z)
  // The far end's lead, mirrored: toward where the run comes from.
  const farLead =
    far && way.exit === "port"
      ? leadOut(far, sideToward(far, start.p[1]))
      : null
  const farY = farLead ? farLead[farLead.length - 1][1] : null
  const first = way.hops.findIndex((h) => pathways.has(h.key))
  const startLead = leadOut(
    start,
    sideToward(start, startTargetY(input, first, farY))
  )
  const pts: Vec3[] = [...startLead]
  const spans: WayRun["spans"] = []
  let cur: Vec3 = startLead[startLead.length - 1]
  // The depth (rack frame z) the run moves across the face at.
  const faceZ = cur[2]
  let exitAt: Vec3 | null = null
  const laneOf = (key: string): Lane =>
    lanes.get(key)?.get(way.cable_id) ?? { u: 0, v: 0, layer: 0 }
  for (let i = 0; i < way.hops.length; i++) {
    const hop = way.hops[i]
    const p = pathways.get(hop.key)
    if (!p) continue
    if (p.kind === "horizontal") {
      const g = p.geo as ManagerGeo
      const [, hy, hz] = L(0, g.cy, (g.z0 + g.z1) / 2)
      // Out to the manager's channel at its unit, beside the port.
      pts.push([cur[0], hy, cur[2]], [cur[0], hy, hz])
      cur = [cur[0], hy, hz]
      continue
    }
    if (p.kind === "vertical") {
      const g = p.geo as ManagerGeo
      const lane = laneOf(p.key)
      const [lx, , lz] = L(g.cx + lane.u, g.cy + lane.v, 0)
      const yLeave = leaveY(input, i, cur[1], farY)
      if (g.open === "ends") {
        // A closed channel: in at its end, beside it until then.
        const endY = yLeave >= cur[1] ? g.z1 / 1000 : g.z0 / 1000
        pts.push([lx, cur[1], cur[2]], [lx, endY, cur[2]], [lx, endY, lz])
      } else {
        // Along the face to the manager, then back into its lane.
        pts.push([lx, cur[1], cur[2]], [lx, cur[1], lz])
      }
      pts.push([lx, yLeave, lz])
      spans.push({
        key: p.key,
        y0: Math.min(cur[1], yLeave),
        y1: Math.max(cur[1], yLeave),
        at: [lx, lz],
      })
      cur = [lx, yLeave, lz]
      continue
    }
    if (p.kind === "channel") {
      const g = p.geo as ChannelGeo
      const [cx, , cz] = L(g.x, g.y, 0)
      if (far && i === way.hops.length - 1) continue
      // A PDU's own cord: along its channel.
      const y = leaveY(input, i, cur[1], farY)
      pts.push([cx, cur[1], faceZ], [cx, cur[1], cz], [cx, y, cz])
      cur = [cx, y, cz]
      continue
    }
    {
      const g = p.geo as EntryGeo
      const lane = laneOf(p.key)
      const [ex, , ez] = L(g.x + lane.u, g.y + lane.v, 0)
      const top = p.surface !== "bottom" && p.surface !== "side"
      if (p.surface === "side") {
        const [, ey] = L(0, 0, g.z)
        pts.push([cur[0], ey, cur[2]], [ex, ey, ez])
        exitAt = [ex + Math.sign(ex) * ENTRY_OUT_M, ey, ez]
      } else {
        const under = top ? underRoof(topUnitM, heightM) : baseM / 2
        const out = top ? heightM + ENTRY_OUT_M : -ENTRY_OUT_M
        pts.push([cur[0], under, cur[2]], [ex, under, ez])
        exitAt = [ex, out, ez]
      }
      pts.push(exitAt)
      cur = exitAt
      continue
    }
  }
  if (farLead) {
    // Lane → out of the face → port, the start's lead mirrored.
    const back = [...farLead].reverse()
    const lane = back[0]
    if (spans.length) {
      // Out of the manager at the far lane's height, to its depth, along it.
      pts.push([cur[0], lane[1], cur[2]], [cur[0], lane[1], lane[2]], ...back)
    } else {
      // No manager (a cord to a PDU in its channel, a patch through a
      // horizontal manager): across at the run's height to beside the far
      // port, then up or down there - beside the gear, never through it.
      pts.push([lane[0], cur[1], cur[2]], [lane[0], lane[1], cur[2]], ...back)
    }
  } else if (!exitAt && (way.exit === "top" || way.exit === "bottom")) {
    // An open frame: out over the top (under the bottom) of the manager.
    exitAt = [
      cur[0],
      way.exit === "top" ? heightM + ENTRY_OUT_M : -ENTRY_OUT_M,
      cur[2],
    ]
    pts.push(exitAt)
  }
  return { points: squared(pts), exit: exitAt, spans }
}

/** Where the run heads first from its port (rack frame y, m), to pick
 * the lane it dresses on: its first hop's height (a horizontal manager's,
 * an entry's end, the height it leaves a manager at), else the far
 * port's. */
function startTargetY(
  input: WayRunInput,
  first: number,
  farY: number | null
): number {
  const { pathways, way, start, heightM } = input
  if (first < 0) return farY ?? start.p[1]
  const p = pathways.get(way.hops[first].key)!
  if (p.kind === "horizontal") {
    const g = p.geo as ManagerGeo
    return (g.z0 + g.z1) / 2000
  }
  if (p.kind === "entry") return p.surface === "bottom" ? 0 : heightM
  return leaveY(input, first, start.p[1], farY)
}

/** The height (rack frame y, m) a way leaves hop `i` at: the far port's
 * lane (`farY`), the next hop's (an entry: the manager's end toward it),
 * else the hop's own `leave_u` end of the manager. */
function leaveY(
  input: WayRunInput,
  i: number,
  curY: number,
  farY: number | null
): number {
  const { way, pathways, far, heightM } = input
  const p = pathways.get(way.hops[i].key)
  const next = way.hops.slice(i + 1).find((h) => pathways.has(h.key))
  const g = p?.geo as ManagerGeo | ChannelGeo | undefined
  const z0 = g ? g.z0 / 1000 : 0
  const z1 = g ? g.z1 / 1000 : heightM
  if (next) {
    const n = pathways.get(next.key)!
    if (n.kind === "entry") return n.surface === "bottom" ? z0 : z1
    if (n.kind === "horizontal") {
      const ng = n.geo as ManagerGeo
      return (ng.z0 + ng.z1) / 2000
    }
  }
  if (far && way.exit === "port") return farY ?? far.stub[1]
  if (way.exit === "top") return z1
  if (way.exit === "bottom") return z0
  return curY
}

/** The height a way crosses under the roof at (m): between the top unit and
 * the roof's underside, clear of both. */
export function underRoof(topUnitM: number, heightM: number): number {
  const roof = heightM - 0.005
  return roof - topUnitM > 0.006
    ? (topUnitM + roof) / 2
    : heightM - UNDER_ROOF_M
}

/** `points` without repeats and with collinear inner points dropped. */
export function squared(points: readonly Vec3[]): Vec3[] {
  const out: Vec3[] = []
  for (const p of points) {
    const last = out[out.length - 1]
    if (
      out.length > 0 &&
      Math.hypot(p[0] - last[0], p[1] - last[1], p[2] - last[2]) < 1e-5
    )
      continue
    if (out.length >= 2) {
      const a = out[out.length - 2]
      const b = out[out.length - 1]
      const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]]
      const v = [p[0] - b[0], p[1] - b[1], p[2] - b[2]]
      const cross = Math.hypot(
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0]
      )
      const dot = u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
      if (cross < 1e-9 && dot > 0) out.pop()
    }
    out.push([...p] as Vec3)
  }
  return out
}

// ── the lanes of a rack ─────────────────────────────────────────────────────

/** Every manager's and entry's lanes for the ways of one rack. */
export function rackLanes(
  pathways: ReadonlyMap<string, ScenePathway>,
  ways: readonly Pick<
    SceneWay,
    "cable_id" | "numid" | "hops" | "type" | "outer_diameter_mm"
  >[]
): Map<string, Map<string, Lane>> {
  const members = new Map<
    string,
    { id: string; dia: number; numid?: number | null }[]
  >()
  for (const w of ways) {
    const dia = wayDiameterMm(w.type, w.outer_diameter_mm)
    for (const k of new Set(w.hops.map((h) => h.key))) {
      const p = pathways.get(k)
      if (!p || (p.kind !== "vertical" && p.kind !== "entry")) continue
      let m = members.get(k)
      if (!m) members.set(k, (m = []))
      m.push({ id: w.cable_id, dia, numid: w.numid })
    }
  }
  const out = new Map<string, Map<string, Lane>>()
  for (const [k, cables] of members) {
    const p = pathways.get(k)!
    if (p.kind === "vertical") {
      const { w, d } = innerSize(p as ScenePathway & { geo: ManagerGeo })
      out.set(k, managerLanes(w, d, (p.geo as ManagerGeo).open, cables))
    } else {
      const g = p.geo as EntryGeo
      // Through an opening: spread across it, a margin from its edges.
      out.set(k, managerLanes(g.w * 0.8, g.d * 0.7, "front", cables))
    }
  }
  return out
}

// ── where a way leaves its rack, for the room's run ────────────────────────

/** A rack's frame for `wayRun` (m): its depth, height, unit 1 and top unit. */
export function rackFrameM(rack: SceneRack): {
  depthM: number
  heightM: number
  baseM: number
  topUnitM: number
} {
  const { depth, height } = rackFootprintM(rack)
  const baseM = rackBaseM(rack)
  return {
    depthM: depth,
    heightM: height,
    baseM,
    topUnitM: baseM + rack.u_height * mm(PANEL_MM.uPitch),
  }
}

/**
 * Where each way of `rack` that leaves it (by an entry, or over an open
 * frame's manager) comes out, in the rack's frame (m), by cable and end
 * (`${cable}|A`): the room's run of that cable starts there instead of at
 * the port, so the cable reads as one, rack → tray → rack. Independent of
 * the port: an entry's lane, or the manager's.
 */
export function rackWayExits(rack: SceneRack): Map<string, Vec3> {
  const out = new Map<string, Vec3>()
  const ways = rack.ways ?? []
  if (!ways.length) return out
  const pathways = new Map((rack.pathways ?? []).map((p) => [p.key, p]))
  const lanes = rackLanes(pathways, ways)
  const frame = rackFrameM(rack)
  const nowhere: PortAnchor = { p: [0, 0, 0], stub: [0, 0, 0] }
  for (const way of ways) {
    if (way.end === "AB" || way.exit === "port" || !way.exit) continue
    const run = wayRun({ ...frame, pathways, way, lanes, start: nowhere })
    if (run.exit) out.set(`${way.cable_id}|${way.end}`, run.exit)
  }
  return out
}

// ── from afar: bundles ──────────────────────────────────────────────────────

/** What a rack's ways layer draws at a tier: each cable up close, one
 * bundle per manager further off (cheap, and all a rack reads as there). */
export function wayLod(tier: Tier): "cables" | "bundles" {
  return tier === "detail" ? "cables" : "bundles"
}

/** One manager's cables as one tube: its axis at the manager's inner
 * centre (rack frame), over the heights they run (m), as thick as their
 * cross-sections together and never wider than the manager's inside. */
export interface Bundle {
  key: string
  at: [number, number]
  y0: number
  y1: number
  radius: number
  color: string
  count: number
}

export function bundles(
  depthM: number,
  pathways: ReadonlyMap<string, ScenePathway>,
  runs: readonly {
    spans: WayRun["spans"]
    dia: number
    color: string
  }[]
): Bundle[] {
  const by = new Map<
    string,
    {
      y0: number
      y1: number
      area: number
      colors: Map<string, number>
      n: number
    }
  >()
  for (const r of runs) {
    for (const s of r.spans) {
      let b = by.get(s.key)
      if (!b)
        by.set(
          s.key,
          (b = { y0: s.y0, y1: s.y1, area: 0, colors: new Map(), n: 0 })
        )
      b.y0 = Math.min(b.y0, s.y0)
      b.y1 = Math.max(b.y1, s.y1)
      b.area += (r.dia * r.dia) / 4
      b.colors.set(r.color, (b.colors.get(r.color) ?? 0) + 1)
      b.n += 1
    }
  }
  const out: Bundle[] = []
  for (const [key, b] of [...by].sort((a, c) => (a[0] < c[0] ? -1 : 1))) {
    const p = pathways.get(key)
    if (!p || p.kind !== "vertical") continue
    const g = p.geo as ManagerGeo
    const { w, d } = innerSize(p as ScenePathway & { geo: ManagerGeo })
    // r² = Σ (d/2)²: the cables' area together, packed loosely (×1.2).
    const r = Math.min(Math.sqrt(b.area * 1.2), Math.min(w, d) / 2) / 1000
    const [x, , z] = rackLocal(depthM, g.cx, g.cy, 0)
    const color = [...b.colors].sort(
      (a, c) => c[1] - a[1] || (a[0] < c[0] ? -1 : 1)
    )[0][0]
    out.push({
      key,
      at: [x, z],
      y0: b.y0,
      y1: b.y1,
      radius: Math.max(r, 0.002),
      color,
      count: b.n,
    })
  }
  return out
}

// ── fill, indicative ────────────────────────────────────────────────────────

/** How full a manager or an entry is, indicatively: its cables' cross-
 * sections over its usable area (inner size × its fill limit, 40 % by
 * default). 1 is at the limit. Phase 4 counts it properly. */
export function fillShare(
  innerW: number,
  innerD: number,
  limitPct: number,
  dias: readonly number[]
): number {
  const usable = Math.max(innerW * innerD, 1) * (Math.max(limitPct, 1) / 100)
  const used = dias.reduce((s, d) => s + (Math.PI * d * d) / 4, 0)
  return used / usable
}

/** The recorded ways through a pathway and how full they make it, of its
 * limit (`fillShare`). */
export interface PathwayLoad<TWay> {
  ways: TWay[]
  share: number
}

type LoadWay = Pick<SceneWay, "hops" | "state" | "type" | "outer_diameter_mm">

/** Each manager's and entry's load, by key; a proposed way is not
 * counted. */
export function pathwayLoads<TWay extends LoadWay>(
  pathways: ReadonlyMap<string, ScenePathway>,
  ways: readonly TWay[]
): Map<string, PathwayLoad<TWay>> {
  const through = new Map<string, TWay[]>()
  for (const w of ways) {
    if (w.state !== "recorded") continue
    for (const k of new Set(w.hops.map((h) => h.key))) {
      const list = through.get(k) ?? []
      list.push(w)
      through.set(k, list)
    }
  }
  const out = new Map<string, PathwayLoad<TWay>>()
  for (const p of pathways.values()) {
    if (p.kind === "channel") continue
    const size =
      p.kind === "entry"
        ? { w: (p.geo as EntryGeo).w, d: (p.geo as EntryGeo).d }
        : innerSize(p as ScenePathway & { geo: ManagerGeo })
    const mine = through.get(p.key) ?? []
    out.set(p.key, {
      ways: mine,
      share: fillShare(
        size.w,
        size.d,
        p.fill_limit_pct,
        mine.map((w) => wayDiameterMm(w.type, w.outer_diameter_mm))
      ),
    })
  }
  return out
}

/** Each manager's and entry's indicative fill colour, by key. */
export function pathwayFills(
  pathways: ReadonlyMap<string, ScenePathway>,
  ways: readonly LoadWay[]
): Map<string, string> {
  return new Map(
    [...pathwayLoads(pathways, ways)].map(([k, l]) => [k, fillColor(l.share)])
  )
}

/** The fill overlay's colour for a share of the limit: green under 70 %,
 * amber to the limit, red past it. */
export function fillColor(share: number): string {
  if (share >= 1) return "#dc2626"
  if (share >= 0.7) return "#d97706"
  return "#16a34a"
}
