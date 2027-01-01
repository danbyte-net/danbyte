import type { RackManager } from "./rack-managers"
import { managerPlaceM, rackManagers } from "./rack-managers"
import { layManagers } from "./manager-lay"
import type {
  LayCable,
  LayManager,
  LayPort,
  LayVertical,
  P3,
} from "./manager-lay"
import { underRoof } from "./way-geometry"
import type {
  ManagerGeo,
  ScenePathway,
  SceneWay,
  Vec3,
  WayRun,
} from "./way-geometry"
import type { SceneRack } from "./world"

/**
 * The cable ways of a rack that run through its horizontal managers, laid
 * in order through their openings (manager-lay). It is a shape only: the
 * recorded way, its length and its fill stay as they are.
 */

/** A way to lay: its ends as they are drawn, and its squared run. */
export interface WayToLay {
  way: SceneWay
  start: { p: Vec3; stub: Vec3; plugM: number }
  far: { p: Vec3; stub: Vec3; plugM: number } | null
  run: WayRun
  /** Half its width and its bend limit (m). */
  radius: number
  bend: number
}

interface Frame {
  at: (p: Vec3) => P3
  dir: (d: Vec3) => P3
  back: (p: P3) => Vec3
}

/** One face's frame: mm, right and behind as seen from it. */
function faceFrame(planeM: number, rear: boolean): Frame {
  const s = rear ? 1 : -1
  return {
    at: ([x, y, z]) => [s * x * 1000, -s * (z - planeM) * 1000, y * 1000],
    dir: ([x, y, z]) => [s * x, -s * z, y],
    back: ([x, y, z]) => [(s * x) / 1000, z / 1000, planeM - (s * y) / 1000],
  }
}

/** Steel of a ring and how round its opening is, when it doesn't say. */
const RING_HALF = 4

function layManager(m: RackManager, z: number): LayManager | null {
  const run = m.part?.run
  if (!run) return null
  const [, d, h] = run.s
  const length = run.s[0] ?? 430
  const sides = m.part!.passes.filter(
    (p) => p.kind === "finger" && Math.abs(p.out[2]) > 0.9
  )
  const brush = m.part!.passes.find((p) => p.kind === "brush")
  if (!sides.length && !brush) return null
  return {
    key: m.pathway.key,
    x0: run.at[0] - length / 2,
    x1: run.at[0] + length / 2,
    y0: run.at[1] - d / 2,
    y1: run.at[1] + d / 2,
    z0: z + run.at[2] - h / 2,
    z1: z + run.at[2] + h / 2,
    brush: brush && {
      x0: brush.at[0] - brush.s[0] / 2,
      x1: brush.at[0] + brush.s[0] / 2,
      z0: z + brush.at[2] - brush.s[2] / 2,
      z1: z + brush.at[2] + brush.s[2] / 2,
      deep: brush.at[1] + brush.s[1] / 2,
    },
    slots: sides.map((p) => ({
      name: p.name.replace(/^pass:/, ""),
      side: p.out[2] > 0 ? 1 : -1,
      x0: p.at[0] - p.s[0] / 2,
      x1: p.at[0] + p.s[0] / 2,
      y0: p.at[1] - p.s[1] / 2,
      y1: p.at[1] + p.s[1] / 2,
      z: z + p.at[2],
      wall: p.s[2],
    })),
    rings: m
      .part!.passes.filter((p) => p.kind === "d-ring")
      .map((p) => ({
        x: p.at[0],
        half: p.s[0] / 2 || RING_HALF,
        y0: p.at[1] - p.s[1] / 2,
        y1: p.at[1] + p.s[1] / 2,
        z0: z + p.at[2] - p.s[2] / 2,
        z1: z + p.at[2] + p.s[2] / 2,
        corner: p.corner ?? 0,
      })),
  }
}

/** A vertical manager in a face's frame; null: no way in from this face. */
function layVertical(
  p: ScenePathway,
  depthM: number,
  f: Frame,
  rear: boolean
): LayVertical | null {
  const g = p.geo as ManagerGeo
  const open =
    g.open === "inner"
      ? "inner"
      : g.open === (rear ? "rear" : "front")
        ? "front"
        : null
  if (!open) return null
  const corner = (x: number, y: number): P3 =>
    f.at([-x / 1000, 0, -depthM / 2 + y / 1000])
  const [a, b] = [corner(g.x0, g.y0), corner(g.x1, g.y1)]
  return {
    key: p.key,
    x0: Math.min(a[0], b[0]),
    x1: Math.max(a[0], b[0]),
    y0: Math.min(a[1], b[1]),
    y1: Math.max(a[1], b[1]),
    z0: g.z0,
    z1: g.z1,
    wall: g.wall,
    open,
  }
}

/** One face of a rack to lay: plain data, so a worker can take it. */
export interface LayFace {
  /** The front of its managers (rack frame z, m). */
  planeM: number
  rear: boolean
  input: Parameters<typeof layManagers>[0]
  /** Each way's ports, before their plugs; `flip`: laid from its far end. */
  plugs: { id: string; from: P3; to: P3 | null; flip?: boolean }[]
}

/** A way's line through the managers (rack frame, m). */
export interface LaidWay {
  points: Vec3[]
  outside: boolean
  crowded: boolean
}

/** Lays the faces' ways, by way id. */
export function layFaces(faces: readonly LayFace[]): Map<string, LaidWay> {
  const out = new Map<string, LaidWay>()
  for (const { planeM, rear, input, plugs } of faces) {
    const { back } = faceFrame(planeM, rear)
    let laid = layManagers(input)
    // A slot somebody chose that has no room: then the nearest one that has.
    const tight = new Set(
      input.cables
        .filter((c) => {
          const l = laid.get(c.id)
          return c.slots && (!l || l.outside || l.crowded)
        })
        .map((c) => c.id)
    )
    if (tight.size)
      laid = layManagers({
        ...input,
        cables: input.cables.map((c) =>
          tight.has(c.id) ? { ...c, slots: undefined } : c
        ),
      })
    for (const { id, from, to, flip } of plugs) {
      const l = laid.get(id)
      if (!l) continue
      const points = [from, ...l.points, ...(to ? [to] : [])].map(back)
      out.set(id, { ...l, points: flip ? points.reverse() : points })
    }
  }
  return out
}

/** What somebody chose for the cable in the managers on its way. */
function choices(
  way: SceneWay,
  both: boolean
): Pick<LayCable, "slots" | "bundle"> {
  const [first, last] = [way.hops.at(0), way.hops.at(-1)]
  const a = first?.openings?.[way.end === "B" ? "B" : "A"]
  const b = both ? last?.openings?.B : undefined
  const bundle = way.hops.find((h) => h.bundle)?.bundle
  return {
    ...((a || b) && { slots: { a, b } }),
    ...(bundle && { bundle }),
  }
}

/**
 * What there is to lay in a rack. A way this doesn't know - no horizontal
 * manager with openings, or ports on both faces - is left out and drawn as
 * its squared run.
 */
export function facesToLay({
  rack,
  depthM,
  heightM,
  topUnitM,
  baseM,
  doorM,
  pathways,
  ways,
}: {
  rack: SceneRack
  depthM: number
  heightM: number
  topUnitM: number
  baseM: number
  /** The inside of a closed front door, rack frame z. */
  doorM: number | null
  pathways: ReadonlyMap<string, ScenePathway>
  ways: readonly WayToLay[]
}): LayFace[] {
  const out: LayFace[] = []
  const all = rackManagers(rack)
  for (const rear of [false, true]) {
    const here = all.filter((m) => m.rear === rear)
    if (!here.length) continue
    const planeM = managerPlaceM(rack, here[0], depthM).z
    const frame = faceFrame(planeM, rear)
    const managers = here.flatMap(
      (m) => layManager(m, managerPlaceM(rack, m, depthM).y * 1000) ?? []
    )
    if (!managers.length) continue
    const known = new Set(managers.map((m) => m.key))
    const brushes = new Set(managers.flatMap((m) => (m.brush ? [m.key] : [])))
    const verticals = [...pathways.values()].flatMap((p) =>
      p.kind === "vertical" ? (layVertical(p, depthM, frame, rear) ?? []) : []
    )
    const ups = new Set(verticals.map((v) => v.key))
    const port = (
      e: WayToLay["start"],
      bend: number,
      other = false
    ): { lay: LayPort; plug: P3 } | null => {
      const d: Vec3 = [
        e.stub[0] - e.p[0],
        e.stub[1] - e.p[1],
        e.stub[2] - e.p[2],
      ]
      const l = Math.hypot(...d)
      if (e.plugM < 0 || l < 1e-9) return null
      const dir = frame.dir([d[0] / l, d[1] / l, d[2] / l])
      // Only a port on this face, or on the other one.
      if ((other ? -dir[1] : dir[1]) > -0.5) return null
      const plug = frame.at(e.p)
      // A plug nobody draws is as long as one is, without the stub behind it:
      // past that there is no way back between a manager's fingers.
      const k = Math.min(e.plugM * 1000, bend < 0.02 ? 44 : 25)
      return {
        lay: { p: [0, 1, 2].map((i) => plug[i] + dir[i] * k) as P3, dir },
        plug,
      }
    }
    const plugs: LayFace["plugs"] = []
    const cables: LayCable[] = []
    for (const { way, start, far, run, radius, bend } of ways) {
      const hops = way.hops.flatMap((h) => pathways.get(h.key) ?? [])
      if (!hops.some((h) => known.has(h.key))) continue
      // Through a brush from this face to the other: from its port here.
      if (far && hops.length === 1 && brushes.has(hops[0].key)) {
        const near = port(start, bend) ? start : far
        const [p, q] = [
          port(near, bend),
          port(near === start ? far : start, bend, true),
        ]
        if (p && q) {
          plugs.push({
            id: way.id,
            from: p.plug,
            to: q.plug,
            flip: near !== start,
          })
          cables.push({
            id: way.id,
            numid: way.numid,
            r: radius * 1000,
            bend: bend * 1000,
            a: p.lay,
            b: q.lay,
            via: { a: null, up: null, b: null, through: hops[0].key },
          })
          continue
        }
      }
      const a = port(start, bend)
      const b = far ? port(far, bend) : null
      if (!a || (far && !b)) continue
      const kinds = hops.map((h) => h.kind[0]).join("")
      // From one port to another on this face a brush is no channel.
      const channel = (h: ScenePathway) => (brushes.has(h.key) ? null : h.key)
      let via: LayCable["via"] | null = null
      if (far && kinds === "h") via = { a: channel(hops[0]), up: null, b: null }
      else if (/^h?vh?$/.test(kinds) || (!far && /^hve$/.test(kinds)))
        via = {
          a: kinds[0] === "h" ? channel(hops[0]) : null,
          up: hops[kinds.indexOf("v")].key,
          b: far && kinds.endsWith("h") ? channel(hops[hops.length - 1]) : null,
        }
      else if (far) via = { a: null, up: null, b: null }
      if (!via || (via.up && !ups.has(via.up))) continue
      let tail: LayCable["tail"]
      let level: number | undefined
      if (!far) {
        const exit = run.exit && frame.at(run.exit)
        if (!exit || way.exit === "side" || way.exit === "port") continue
        const top = way.exit !== "bottom"
        const entry = hops[hops.length - 1]
        const s = top ? 1 : -1
        tail =
          entry.kind === "entry"
            ? [
                [
                  exit[0],
                  exit[1],
                  (top ? underRoof(topUnitM, heightM) : baseM / 2) * 1000,
                ],
                exit,
              ]
            : [exit]
        // Over an open frame: across to where the room's run goes on.
        if (tail.length === 1) level = exit[2] - s * 250
      }
      plugs.push({ id: way.id, from: a.plug, to: b?.plug ?? null })
      cables.push({
        id: way.id,
        numid: way.numid,
        r: radius * 1000,
        bend: bend * 1000,
        a: a.lay,
        b: b?.lay ?? null,
        tail,
        level,
        via,
        ...choices(way, !!far),
      })
    }
    if (!cables.length) continue
    out.push({
      planeM,
      rear,
      input: {
        managers,
        verticals,
        cables,
        front: doorM == null ? null : frame.at([0, 0, doorM])[1],
      },
      plugs,
    })
  }
  return out
}
