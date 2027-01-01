/**
 * Cable trays as wire baskets (docs/architecture/floor-plans.md → 3D):
 * where every wire and every support of the room's trays goes. Pure - it
 * answers instance matrices, tray-mesh.tsx draws them.
 *
 * A run is one straight piece of a tray. A side wire is left out wherever
 * it would cross the inside of another basket at the same height, so a
 * corner, a tee and a crossing are open and floored with wire, at any
 * angle. Supports are decoration: picked per point, never recorded.
 */
import {
  TRAY_H_M,
  TRAY_W_M,
  WALL_THICKNESS_M,
  cellToWorld,
  TRAY_RAIL_T_M,
  mm,
  rackFootprintM,
  tileWorldPose,
  trayBoxM,
  trayElevationM,
  wallSegmentsWithOpenings,
} from "./world"
import type {
  ScenePayload,
  SceneRaisedFloor,
  SceneTile,
  SceneTray,
  SceneWall,
} from "./world"

type Pt = [number, number]
type V3 = [number, number, number]

/** A basket wire's radius, and the pitch of its cross wires. */
export const WIRE_R_M = 0.003
const HOOP_PITCH_M = 0.1
/** The simple rails drawn from further off. */
const RAIL_R_M = 0.008
const RUNG_R_M = 0.006
const RUNG_PITCH_M = 0.5
/** What changes between wires and rails as one piece. */
const PIECE_M = 3

/** The furthest apart two supports stand. */
export const SUPPORT_PITCH_M = 1.8
/** The widest gap a wall bracket spans, from the tray's edge. */
export const BRACKET_REACH_M = 0.3
/** The tallest posts on a rack's roof; over that the tray hangs. */
const POST_MAX_M = 1.5
/** How far a support may move along the tray to find a wall or a roof. */
const NUDGES_M = [0, 0.2, -0.2, 0.4, -0.4]

/** Instance matrices, sixteen numbers each. */
export class Matrices {
  readonly data: number[] = []
  get count(): number {
    return this.data.length / 16
  }
  /** A unit cylinder standing on its middle, laid from `p` to `q`. */
  rod(p: V3, q: V3, r: number): void {
    const d: V3 = [q[0] - p[0], q[1] - p[1], q[2] - p[2]]
    const len = Math.hypot(...d)
    if (len < 1e-6) return
    const y: V3 = [d[0] / len, d[1] / len, d[2] / len]
    const ref: V3 = Math.abs(y[1]) > 0.9 ? [1, 0, 0] : [0, 1, 0]
    let x = cross(y, ref)
    const lx = Math.hypot(...x)
    x = [x[0] / lx, x[1] / lx, x[2] / lx]
    const z = cross(x, y)
    this.data.push(
      ...[x[0] * r, x[1] * r, x[2] * r, 0, ...d, 0],
      ...[z[0] * r, z[1] * r, z[2] * r, 0],
      ...[(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2, 1]
    )
  }
  /** A shape in the run's own frame (x along `u`, y up, z across), scaled. */
  placed(at: V3, u: Pt, [sx, sy, sz]: V3 = [1, 1, 1]): void {
    this.data.push(
      ...[u[0] * sx, 0, u[1] * sx, 0, 0, sy, 0, 0],
      ...[-u[1] * sz, 0, u[0] * sz, 0, ...at, 1]
    )
  }
}

const cross = (a: V3, b: V3): V3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
]

export interface TrayRun {
  /** Index of its tray. */
  tray: number
  /** Its basket's width and height. */
  w: number
  h: number
  /** The tray's datum, half a section above the basket's floor. */
  y: number
  a: Pt
  b: Pt
  /** Unit direction a → b, and the length between them. */
  u: Pt
  len: number
  /** How far the basket reaches past `a` and `b`, to a corner's outside. */
  ext: [number, number]
  /** The directions of the tray's stretches before and after this one. */
  before: Pt | null
  after: Pt | null
}

/** Every straight run of the trays, in metres, reaching into its corners. */
export function trayRuns(
  plan: ScenePayload["plan"],
  trays: readonly SceneTray[],
  areas?: SceneRaisedFloor[]
): TrayRun[] {
  const runs: TrayRun[] = []
  trays.forEach((t, tray) => {
    const y = trayElevationM(plan, t, areas)
    const { w, h } = trayBoxM(t)
    const pts = t.points.map(([x, z]) => cellToWorld(plan, x, z))
    let last: TrayRun | null = null
    for (let i = 0; i + 1 < pts.length; i++) {
      const [a, b] = [pts[i], pts[i + 1]]
      const len = Math.hypot(b[0] - a[0], b[1] - a[1])
      if (len < 1e-4) continue
      const u: Pt = [(b[0] - a[0]) / len, (b[1] - a[1]) / len]
      const run: TrayRun = {
        ...{ tray, w, h, y, a, b, u, len, ext: [0, 0] },
        ...{ before: last?.u ?? null, after: null },
      }
      if (last) last.after = u
      last = run
      runs.push(run)
    }
  })
  // Ends that share a point turn a corner: both reach to its outside. An
  // end that goes straight on into the next run stays where it is.
  const ends = new Map<
    string,
    { id: string; out: Pt; y: number; w: number }[]
  >()
  const key = (p: Pt) => `${Math.round(p[0] * 1e3)}:${Math.round(p[1] * 1e3)}`
  const each = (
    fn: (r: TrayRun, i: 0 | 1, p: Pt, out: Pt, id: string) => void
  ) =>
    runs.forEach((r, n) => {
      fn(r, 0, r.a, [-r.u[0], -r.u[1]], `${n}a`)
      fn(r, 1, r.b, r.u, `${n}b`)
    })
  each((r, _, p, out, id) => {
    const k = key(p)
    ends.set(k, [...(ends.get(k) ?? []), { id, out, y: r.y, w: r.w }])
  })
  each((r, i, p, out, id) => {
    let reach = 0
    for (const o of ends.get(key(p)) ?? []) {
      if (o.id === id || !sameLevel(o.y, r.y)) continue
      // 1: the other run comes straight back, -1: it goes straight on.
      const dot = o.out[0] * out[0] + o.out[1] * out[1]
      if (dot < -0.9999) return
      const half = Math.acos(Math.min(1, Math.max(-1, -dot))) / 2
      reach = Math.max(reach, Math.min(o.w, (o.w / 2) * Math.tan(half)))
    }
    r.ext[i] = reach
  })
  return runs
}

/** The top of a run's sides. */
const topOf = (r: { y: number; h: number }) => r.y - TRAY_H_M / 2 + r.h

const sameLevel = (a: number, b: number) => Math.abs(a - b) < TRAY_H_M / 2

const at = (r: TrayRun, t: number, off: number): Pt => [
  r.a[0] + r.u[0] * t - r.u[1] * off,
  r.a[1] + r.u[1] * t + r.u[0] * off,
]

/** Where a side of `run` (at `off` across it) is drawn: its whole length
 * less what lies inside another basket at the same height. */
export function sideSpans(
  run: TrayRun,
  off: number,
  runs: readonly TrayRun[]
): Pt[] {
  let spans: Pt[] = [[-run.ext[0], run.len + run.ext[1]]]
  const p = at(run, 0, off)
  const eps = 1e-4
  for (const o of runs) {
    if (o === run || !sameLevel(o.y, run.y)) continue
    const dx = p[0] - o.a[0]
    const dz = p[1] - o.a[1]
    let lo = -Infinity
    let hi = Infinity
    // Inside the other's length, then inside its width.
    for (const [base, slope, min, max] of [
      [
        dx * o.u[0] + dz * o.u[1],
        run.u[0] * o.u[0] + run.u[1] * o.u[1],
        -o.ext[0] + eps,
        o.len + o.ext[1] - eps,
      ],
      [
        -dx * o.u[1] + dz * o.u[0],
        -run.u[0] * o.u[1] + run.u[1] * o.u[0],
        -o.w / 2 + eps,
        o.w / 2 - eps,
      ],
    ]) {
      if (Math.abs(slope) < 1e-9) {
        if (base <= min || base >= max) hi = -Infinity
        continue
      }
      const s = [(min - base) / slope, (max - base) / slope]
      lo = Math.max(lo, Math.min(...s))
      hi = Math.min(hi, Math.max(...s))
    }
    if (hi <= lo) continue
    spans = spans.flatMap(([s, e]): Pt[] =>
      hi <= s || lo >= e
        ? [[s, e]]
        : [
            [s, lo],
            [hi, e],
          ]
    )
  }
  return spans.filter(([s, e]) => e - s > 0.005)
}

export interface TraySupport {
  kind: "bracket" | "posts" | "hanger"
  /** Under the tray's centre line. */
  at: Pt
  u: Pt
  y: number
  /** The tray's width. */
  w: number
  /** Bracket: which side the wall is on, and its face from the centre. */
  side: 1 | -1
  reach: number
  /** Posts: the roof they stand on. Hanger: the ceiling. */
  other: number
}

interface WallFace {
  a: Pt
  u: Pt
  len: number
  half: number
  top: number
}
interface Roof {
  x: number
  z: number
  rotY: number
  w: number
  d: number
  top: number
}

/** The walls a bracket can stand on: whole stretches, without the doors
 * and openings and what is left over them. */
function wallFaces(
  plan: ScenePayload["plan"],
  walls: readonly SceneWall[]
): WallFace[] {
  return walls.flatMap((w) => {
    const top = mm(w.height_mm ?? plan.ceiling_mm)
    const half = (w.thickness_mm ? mm(w.thickness_mm) : WALL_THICKNESS_M) / 2
    return wallSegmentsWithOpenings(w.points, w.openings, top)
      .filter((b) => b.y0 === 0)
      .map((b) => {
        const a = cellToWorld(plan, b.x0, b.z0)
        const e = cellToWorld(plan, b.x1, b.z1)
        const len = Math.hypot(e[0] - a[0], e[1] - a[1])
        const u: Pt = [(e[0] - a[0]) / len, (e[1] - a[1]) / len]
        return { a, u, len, half, top }
      })
      .filter((f) => f.len > 0.1)
  })
}

/** The racks with a roof to stand posts on. */
function rackRoofs(
  plan: ScenePayload["plan"],
  tiles: readonly SceneTile[]
): Roof[] {
  return tiles.flatMap((t) => {
    if (!t.rack) return []
    const look = t.rack.look
    if (
      look?.frame === "2-post" ||
      look?.frame === "wall-cabinet" ||
      look?.top === "none"
    )
      return []
    const { centre, rotY } = tileWorldPose(plan, t)
    const { width, depth, height } = rackFootprintM(t.rack)
    return { x: centre[0], z: centre[1], rotY, w: width, d: depth, top: height }
  })
}

function bracketOn(run: TrayRun, p: Pt, faces: WallFace[]) {
  for (const f of faces) {
    if (Math.abs(run.u[0] * f.u[0] + run.u[1] * f.u[1]) < 0.985) continue
    if (f.top < topOf(run)) continue
    const dx = f.a[0] - p[0]
    const dz = f.a[1] - p[1]
    const along = -(dx * f.u[0] + dz * f.u[1])
    if (along < 0.04 || along > f.len - 0.04) continue
    // Across the tray, from its centre line to the wall's.
    const across =
      -(dx + f.u[0] * along) * run.u[1] + (dz + f.u[1] * along) * run.u[0]
    const reach = Math.abs(across) - f.half
    const gap = reach - run.w / 2
    if (gap < -0.02 || gap > BRACKET_REACH_M) continue
    const side: 1 | -1 = across > 0 ? 1 : -1
    return { side, reach }
  }
  return null
}

function roofUnder(run: TrayRun, p: Pt, roofs: Roof[]): number | null {
  const drop = run.y - TRAY_H_M / 2
  for (const r of roofs) {
    if (r.top > drop - 0.05 || r.top < drop - POST_MAX_M) continue
    const c = Math.cos(r.rotY)
    const s = Math.sin(r.rotY)
    const stands = [-1, 1].every((side) => {
      const dx = p[0] - run.u[1] * postX(run.w) * side - r.x
      const dz = p[1] + run.u[0] * postX(run.w) * side - r.z
      return (
        Math.abs(dx * c - dz * s) < r.w / 2 - 0.02 &&
        Math.abs(dx * s + dz * c) < r.d / 2 - 0.02
      )
    })
    if (stands) return r.top
  }
  return null
}

/** What holds an overhead run up, point by point: a wall beside it, else
 * the roof of a rack below, else the ceiling. */
export function runSupports(
  run: TrayRun,
  faces: WallFace[],
  roofs: Roof[],
  ceiling: number
): TraySupport[] {
  if (run.len < 0.3) return []
  const n = Math.ceil(run.len / SUPPORT_PITCH_M)
  const out: TraySupport[] = []
  for (let i = 0; i < n; i++) {
    const mid = ((i + 0.5) / n) * run.len
    const tries = NUDGES_M.map((d) => mid + d).filter(
      (t) => t > 0.1 && t < run.len - 0.1
    )
    const base = { u: run.u, y: run.y, w: run.w, side: 1 as const, reach: 0 }
    const pick = (): TraySupport | null => {
      for (const t of tries) {
        const hit = bracketOn(run, at(run, t, 0), faces)
        if (hit)
          return {
            ...base,
            ...hit,
            kind: "bracket",
            at: at(run, t, 0),
            other: 0,
          }
      }
      for (const t of tries) {
        const top = roofUnder(run, at(run, t, 0), roofs)
        if (top !== null)
          return { ...base, kind: "posts", at: at(run, t, 0), other: top }
      }
      return ceiling > topOf(run) + 0.05
        ? { ...base, kind: "hanger", at: at(run, mid, 0), other: ceiling }
        : null
    }
    const s = pick()
    if (s) out.push(s)
  }
  return out
}

/** The bar a tray lies on, and how far out its posts and rods stand. */
const BAR_M = 0.024
const POST_R_M = 0.011
const HANGER_R_M = 0.004
const postX = (w: number) => w / 2 - 0.01
const hangerX = (w: number) => w / 2 + 0.025

function drawSupport(s: TraySupport, rods: Matrices, bars: Matrices): void {
  const bar = s.y - TRAY_H_M / 2 - BAR_M / 2
  const p = (off: number, y: number): V3 => [
    s.at[0] - s.u[1] * off,
    y,
    s.at[1] + s.u[0] * off,
  ]
  if (s.kind === "bracket") {
    const inner = -s.side * (s.w / 2 + 0.01)
    const wall = s.side * s.reach
    bars.placed(p((inner + wall) / 2, bar), s.u, [
      0.035,
      BAR_M,
      Math.abs(wall - inner),
    ])
    // The L's upright, flat on the wall under the arm.
    const h = 0.2
    bars.placed(p(s.side * (s.reach - 0.006), bar + BAR_M / 2 - h / 2), s.u, [
      0.045,
      h,
      0.012,
    ])
    return
  }
  const hang = s.kind === "hanger"
  const x = hang ? hangerX(s.w) : postX(s.w)
  bars.placed(p(0, bar), s.u, [0.03, BAR_M, 2 * x + 0.03])
  for (const side of [-1, 1])
    rods.rod(
      p(side * x, hang ? bar - 0.02 : s.other),
      p(side * x, hang ? s.other : bar),
      hang ? HANGER_R_M : POST_R_M
    )
}

/** Up to three metres of one run: drawn as wires near by, as rails further
 * off and as a flat band from across a hall. */
export interface TrayPiece {
  tray: number
  centre: V3
  /** Its box: half its size along the world's axes. */
  half: V3
  near: { rods: Matrices; hoops: Matrices }
  far: Matrices
  band: Matrices
  /** The supports under it, at any distance. */
  posts: Matrices
  bars: Matrices
  /** The dividers in it. */
  plates: Matrices
}

/** A divider's thickness. */
const PLATE_M = 0.002

/** Where a run's dividers stand: between two lanes, and in a corner of the
 * tray itself to where the next stretch's meet them. */
function dividersOf(tray: SceneTray, run: TrayRun) {
  const { laid } = tray
  if (!laid) return []
  const inner = (run.w - TRAY_RAIL_T_M) * 1000
  // How far along the run its line meets the one of the stretch next to it,
  // for each metre beside the middle.
  const meet = (next: Pt | null) => {
    if (!next) return 0
    const dot = next[0] * run.u[0] + next[1] * run.u[1]
    if (dot < -0.9) return 0
    return (next[0] * run.u[1] - next[1] * run.u[0]) / (1 + dot)
  }
  const [k0, k1] = [meet(run.before), meet(run.after)]
  return laid.lanes.slice(0, -1).flatMap((l) => {
    if (!l.divider) return []
    const x = l.x_mm + l.width_mm - inner / 2
    const off = mm(laid.reversed ? -x : x)
    return [{ off, lo: off * k0, hi: run.len + off * k1 }]
  })
}

/** The wires along a basket's floor and sides, between its edges: about as
 * close in a wide or a high one as in the usual. */
function floorWires(w: number): number[] {
  const n = Math.max(2, Math.round(w / 0.05))
  return Array.from({ length: n - 1 }, (_, i) => ((i + 1) / n - 0.5) * w)
}
function sideWires(h: number): number[] {
  const n = Math.max(1, Math.round((h - WIRE_R_M) / 0.04) - 1)
  const top = h - TRAY_H_M / 2 - WIRE_R_M
  return Array.from({ length: n + 1 }, (_, i) =>
    i === n ? top : -TRAY_H_M / 2 + ((i + 1) * h) / (n + 1)
  )
}

export interface TrayRoom {
  plan: ScenePayload["plan"]
  trays: readonly SceneTray[]
  areas?: SceneRaisedFloor[]
  walls?: readonly SceneWall[]
  /** The tiles on show: a hidden rack carries no posts. */
  racks?: readonly SceneTile[]
  /** The opened tray: one side is left off, to look into the run. */
  openId?: string | null
  /** Kinds of support left out: a bracket goes with its wall, a hanger with
   * the ceiling. */
  hide?: readonly TraySupport["kind"][]
}

export function trayPieces(room: TrayRoom): {
  runs: TrayRun[]
  pieces: TrayPiece[]
} {
  const { plan, trays } = room
  const runs = trayRuns(plan, trays, room.areas)
  const faces = wallFaces(plan, room.walls ?? [])
  const roofs = rackRoofs(plan, room.racks ?? [])
  const pieces: TrayPiece[] = []
  const crossY = -TRAY_H_M / 2 + WIRE_R_M
  const floorY = crossY + 2 * WIRE_R_M

  for (const run of runs) {
    const tray = trays[run.tray]
    const edge = run.w / 2
    const topY = run.h - TRAY_H_M / 2 - WIRE_R_M
    // Between the floor's wires and the top one.
    const midY = run.h / 2 - TRAY_H_M / 2
    const plates = dividersOf(tray, run)
    const sides = ([-1, 1] as const).map((s) => ({
      off: s * edge,
      spans:
        s === -1 && tray.id === room.openId
          ? []
          : sideSpans(run, s * edge, runs),
    }))
    const stands = (i: number, t: number) =>
      sides[i].spans.some(([s, e]) => t >= s - 1e-3 && t <= e + 1e-3)
    const from = -run.ext[0]
    const total = run.len + run.ext[0] + run.ext[1]
    const n = Math.max(1, Math.round(total / PIECE_M))
    const supports =
      tray.level === "overhead"
        ? runSupports(run, faces, roofs, mm(plan.ceiling_mm)).filter(
            (s) => !room.hide?.includes(s.kind)
          )
        : []
    const p = (t: number, off: number, y: number): V3 => {
      const [x, z] = at(run, t, off)
      return [x, run.y + y, z]
    }
    for (let k = 0; k < n; k++) {
      const s = from + (total * k) / n
      const e = from + (total * (k + 1)) / n
      const last = k === n - 1
      const piece: TrayPiece = {
        tray: run.tray,
        centre: p((s + e) / 2, 0, midY),
        half: [
          (Math.abs(run.u[0]) * (e - s) + run.w) / 2,
          run.h / 2,
          (Math.abs(run.u[1]) * (e - s) + run.w) / 2,
        ],
        near: { rods: new Matrices(), hoops: new Matrices() },
        far: new Matrices(),
        band: new Matrices(),
        posts: new Matrices(),
        bars: new Matrices(),
        plates: new Matrices(),
      }
      const { near, far } = piece
      piece.band.placed(p((s + e) / 2, 0, crossY), run.u, [
        e - s,
        2 * RAIL_R_M,
        run.w,
      ])
      for (const off of floorWires(run.w))
        near.rods.rod(p(s, off, floorY), p(e, off, floorY), WIRE_R_M)
      for (const { off, spans } of sides) {
        // The corner between floor and side is there even when it is open.
        near.rods.rod(p(s, off, floorY), p(e, off, floorY), WIRE_R_M)
        far.rod(p(s, off, floorY), p(e, off, floorY), RAIL_R_M)
        for (const [a, b] of spans) {
          const lo = Math.max(a, s)
          const hi = Math.min(b, e)
          if (hi - lo < 1e-3) continue
          for (const y of sideWires(run.h))
            near.rods.rod(p(lo, off, y), p(hi, off, y), WIRE_R_M)
          far.rod(p(lo, off, topY), p(hi, off, topY), RAIL_R_M)
        }
      }
      for (const { off, lo, hi } of plates) {
        const [a, b] = [Math.max(lo, s), Math.min(hi, e)]
        if (b - a < 1e-3) continue
        const high = topY - floorY - 0.01
        piece.plates.placed(p((a + b) / 2, off, floorY + high / 2), run.u, [
          b - a,
          high,
          PLATE_M,
        ])
      }
      const outer = edge + 2 * WIRE_R_M
      const hoops = Math.max(1, Math.round((e - s) / HOOP_PITCH_M))
      for (let i = 0; i < hoops + (last ? 1 : 0); i++) {
        const t = s + ((e - s) * i) / hoops
        const up = [stands(0, t), stands(1, t)]
        if (up[0] && up[1]) {
          near.hoops.placed(p(t, 0, midY), run.u, [
            1,
            run.h / TRAY_H_M,
            run.w / TRAY_W_M,
          ])
          continue
        }
        near.rods.rod(p(t, -outer, crossY), p(t, outer, crossY), WIRE_R_M)
        up.forEach((on, j) => {
          const off = j ? outer : -outer
          if (on) near.rods.rod(p(t, off, crossY), p(t, off, topY), WIRE_R_M)
        })
      }
      const rungs = Math.max(1, Math.round((e - s) / RUNG_PITCH_M))
      for (let i = 0; i < rungs + (last ? 1 : 0); i++) {
        const t = s + ((e - s) * i) / rungs
        far.rod(p(t, -edge, floorY), p(t, edge, floorY), RUNG_R_M)
      }
      for (const sup of supports) {
        const t =
          (sup.at[0] - run.a[0]) * run.u[0] + (sup.at[1] - run.a[1]) * run.u[1]
        if (t >= s && (t < e || last)) drawSupport(sup, piece.posts, piece.bars)
      }
      pieces.push(piece)
    }
  }
  return { runs, pieces }
}
