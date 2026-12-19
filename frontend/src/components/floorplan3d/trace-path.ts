import * as THREE from "three"

import type { Vec3 } from "./way-geometry"

/**
 * The traced cable in 3D (docs/dcim/racks.md → Trace, floor-plans →
 * Cables in 3D): the pure half - which pieces of which cables it is, in
 * what order, where its ends and pass-through hops are, and the one merged
 * tube both its passes draw. trace-highlight.tsx draws it.
 */

/** One drawn stretch of a traced cable, in the trace's frame: the room's
 * run between racks, or a rack's way. Points run from the cable's A end
 * toward its B end. */
export interface TracePart {
  key: string
  cableId: string
  points: Vec3[]
  /** The jacket's real radius (m); the tube never draws thinner. */
  radius: number
  /** Order within its cable: the A end's way 0, the room's run 1, the B
   * end's way 2 (a way with both ends in one rack 1). */
  rank: number
  /** The cable's ends as `device · port`, for the labels when no
   * end-to-end trace is known. */
  aLabel?: string
  bLabel?: string
  /** Which way the A / B port faces, level (x, z) - out of its rack's
   * front or rear; null where the stretch does not end at a port. */
  aFace?: Face | null
  bFace?: Face | null
}

/** A level direction (x, z), unit length. */
export type Face = [number, number]

/** The end-to-end trace through panels (cable-trace-path's
 * `linearizeTrace`): devices and the cables between them, in walk order -
 * `cables[i]` joins `chips[i]` and `chips[i + 1]`. */
export interface TraceLink {
  chips: { device: string; ports: string[] }[]
  cables: (string | undefined)[]
}

/** An end (A, B) or a pass-through hop (1..n) of the trace. `at` is null
 * when none of its cables is drawn here. */
export interface TraceStop {
  kind: "end" | "hop"
  /** "A" / "B" for ends; the hop's number from 1. */
  name: string
  device: string
  port: string
  at: Vec3 | null
  /** Which way its port faces, for the camera to look at it (null: not
   * known, or a panel's front and rear both in the path). */
  face: Face | null
}

/** A piece in draw order, its points running with the trace. */
export interface TracePiece {
  points: Vec3[]
  radius: number
}

export interface TraceChain {
  pieces: TracePiece[]
  /** Length along the drawn pieces (m), gaps not counted. */
  length: number
  stops: TraceStop[]
}

const d2 = (a: Vec3, b: Vec3) =>
  (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2
const mid = (a: Vec3, b: Vec3): Vec3 => [
  (a[0] + b[0]) / 2,
  (a[1] + b[1]) / 2,
  (a[2] + b[2]) / 2,
]

interface CableChain {
  cableId: string
  pieces: TracePiece[]
  start: Vec3
  end: Vec3
  startFace: Face | null
  endFace: Face | null
}

/** One cable's parts in order (A → B). */
function cableChain(cableId: string, parts: TracePart[]): CableChain | null {
  const own = parts
    .filter((p) => p.cableId === cableId && p.points.length >= 2)
    .sort((a, b) => a.rank - b.rank)
  if (!own.length) return null
  const pieces = own.map((p) => ({ points: p.points, radius: p.radius }))
  return {
    cableId,
    pieces,
    start: pieces[0].points[0],
    end: pieces[pieces.length - 1].points.at(-1)!,
    startFace: own[0].aFace ?? null,
    endFace: own[own.length - 1].bFace ?? null,
  }
}

function flip(c: CableChain): CableChain {
  return {
    cableId: c.cableId,
    pieces: [...c.pieces]
      .reverse()
      .map((p) => ({ ...p, points: [...p.points].reverse() })),
    start: c.end,
    end: c.start,
    startFace: c.endFace,
    endFace: c.startFace,
  }
}

/** `device · port` split back for a stop. */
function splitLabel(label: string | undefined): {
  device: string
  port: string
} {
  if (!label) return { device: "", port: "" }
  const i = label.lastIndexOf(" · ")
  return i < 0
    ? { device: label, port: "" }
    : { device: label.slice(0, i), port: label.slice(i + 3) }
}

/**
 * The trace in draw order. With `link`, every cable of the end-to-end
 * trace drawn here, each turned to run on from the one before; its ends
 * and hops sit where its cables meet (the middle of a panel's front and
 * rear port). Without, the `selected` cable alone, A to B. The whole runs
 * the `selected` cable's way, so A is always its A side.
 */
export function traceChain(
  parts: readonly TracePart[],
  link: TraceLink | null,
  selected: string
): TraceChain {
  const list = [...parts]
  const usable =
    link &&
    link.cables.length === link.chips.length - 1 &&
    link.cables.includes(selected)
  if (!usable) {
    const one = cableChain(selected, list)
    const first = list.find((p) => p.cableId === selected)
    const a = splitLabel(first?.aLabel)
    const b = splitLabel(first?.bLabel)
    return finish(one ? [one] : [], [
      {
        kind: "end",
        name: "A",
        ...a,
        at: one?.start ?? null,
        face: one?.startFace ?? null,
      },
      {
        kind: "end",
        name: "B",
        ...b,
        at: one?.end ?? null,
        face: one?.endFace ?? null,
      },
    ])
  }
  const chains = link.cables.map((id) => (id ? cableChain(id, list) : null))
  // Turn each drawn cable to run with the walk: by the devices its ends
  // name where they tell, else to run on from its neighbours - the first
  // one drawn takes the turn that meets the next one best.
  for (let i = 0; i < chains.length; i++) {
    const c = chains[i]
    if (!c) continue
    const byName = turnByName(c.cableId, list, link.chips[i], link.chips[i + 1])
    if (byName != null) {
      if (byName) chains[i] = flip(c)
      continue
    }
    const prev = i > 0 ? chains[i - 1] : null
    if (prev) {
      if (d2(prev.end, c.end) < d2(prev.end, c.start)) chains[i] = flip(c)
      continue
    }
    const next = i + 1 < chains.length ? chains[i + 1] : null
    if (next) {
      const best = Math.min(
        d2(c.end, next.start),
        d2(c.end, next.end),
        d2(c.start, next.start),
        d2(c.start, next.end)
      )
      if (best === d2(c.start, next.start) || best === d2(c.start, next.end))
        chains[i] = flip(c)
    }
  }
  // The selected cable runs A → B: else the whole trace turns round.
  const sel = link.cables.indexOf(selected)
  const own = cableChain(selected, list)
  let chips = link.chips
  let ordered = chains
  const selChain = chains[sel]
  if (own && selChain && selChain.start !== own.start) {
    ordered = [...chains].reverse().map((c) => (c ? flip(c) : null))
    // A chip's ports run with the walk too.
    chips = [...chips]
      .reverse()
      .map((c) => ({ ...c, ports: [...c.ports].reverse() }))
  }
  const last = chips.length - 1
  const stops: TraceStop[] = chips.map((chip, i) => {
    const before = i > 0 ? ordered[i - 1] : null
    const after = i < ordered.length ? ordered[i] : null
    const at =
      before && after
        ? mid(before.end, after.start)
        : (before?.end ?? after?.start ?? null)
    const face = meanFace([before?.endFace, after?.startFace])
    const end = i === 0 || i === last
    return {
      kind: end ? "end" : "hop",
      name: i === 0 ? "A" : i === last ? "B" : String(i),
      device: chip.device,
      // An end's port is the one its cable lands on: a panel the trace
      // dead-ends in lists its other port first (A) or last (B).
      port: end
        ? ((i === 0 ? chip.ports.at(-1) : chip.ports[0]) ?? "")
        : chip.ports.join(" ⇄ "),
      at,
      face,
    }
  })
  return finish(
    ordered.filter((c): c is CableChain => c != null),
    stops
  )
}

/** Whether a cable drawn A → B runs against the walk from `from` to `to`,
 * by the devices its ends name: true turn it, false keep it, null when
 * the names do not tell (no labels, one device at both ends). */
function turnByName(
  cableId: string,
  parts: readonly TracePart[],
  from: TraceLink["chips"][number] | undefined,
  to: TraceLink["chips"][number] | undefined
): boolean | null {
  const p = parts.find((x) => x.cableId === cableId && (x.aLabel || x.bLabel))
  if (!p || !from || !to || from.device === to.device) return null
  const a = splitLabel(p.aLabel).device
  const b = splitLabel(p.bLabel).device
  if ((a && a === from.device) || (b && b === to.device)) return false
  if ((a && a === to.device) || (b && b === from.device)) return true
  return null
}

/** The faces' mean direction; null when none is known or they cancel (a
 * panel's front and rear port). */
export function meanFace(faces: (Face | null | undefined)[]): Face | null {
  let x = 0
  let z = 0
  let n = 0
  for (const f of faces) {
    if (!f) continue
    x += f[0]
    z += f[1]
    n++
  }
  const h = Math.hypot(x, z)
  return n && h / n > 0.7 ? [x / h, z / h] : null
}

function finish(chains: CableChain[], stops: TraceStop[]): TraceChain {
  const pieces = chains.flatMap((c) => c.pieces)
  let length = 0
  for (const p of pieces)
    for (let i = 1; i < p.points.length; i++)
      length += Math.sqrt(d2(p.points[i - 1], p.points[i]))
  return { pieces, length, stops }
}

/** The hops a camera can step to: placed ones, in order. */
export function traceHops(stops: readonly TraceStop[]): TraceStop[] {
  return stops.filter((s) => s.kind === "hop" && s.at)
}

/** The box round the drawn trace and its placed stops (null: nothing). */
export function traceBox(chain: TraceChain): { min: Vec3; max: Vec3 } | null {
  const min: Vec3 = [Infinity, Infinity, Infinity]
  const max: Vec3 = [-Infinity, -Infinity, -Infinity]
  const add = (p: Vec3) => {
    for (let i = 0; i < 3; i++) {
      min[i] = Math.min(min[i], p[i])
      max[i] = Math.max(max[i], p[i])
    }
  }
  for (const piece of chain.pieces) piece.points.forEach(add)
  for (const s of chain.stops) if (s.at) add(s.at)
  return Number.isFinite(min[0]) ? { min, max } : null
}

// ── the tube ────────────────────────────────────────────────────────────────

/** Around the tube: enough for a round read at the screen floor's size. */
export const TRACE_RADIAL = 10

/**
 * The trace as ONE tube geometry, every piece merged: each ring's vertices
 * sit on the centre line (`position`) with their way out (`aRing`, also
 * the normal), the jacket's real radius (`aRadius`) and how far along the
 * whole trace they are, 0 at A to 1 at B (`aT`). The vertex shader pushes
 * each vertex out by max(real radius, the screen floor), so one geometry
 * holds its thickness at any distance with nothing rebuilt per frame.
 */
export function traceTubeGeometry(
  chain: Pick<TraceChain, "pieces" | "length">,
  radial = TRACE_RADIAL
): THREE.BufferGeometry | null {
  const pos: number[] = []
  const ring: number[] = []
  const rad: number[] = []
  const tt: number[] = []
  const idx: number[] = []
  const total = Math.max(chain.length, 1e-6)
  let along = 0
  const v = new THREE.Vector3()
  for (const piece of chain.pieces) {
    const pts = dedupe(piece.points)
    if (pts.length < 2) continue
    const base = pos.length / 3
    const frames = transportFrames(pts)
    for (let i = 0; i < pts.length; i++) {
      if (i > 0) along += Math.sqrt(d2(pts[i - 1], pts[i]))
      const { n, b } = frames[i]
      for (let k = 0; k < radial; k++) {
        const a = (k / radial) * Math.PI * 2
        v.copy(n).multiplyScalar(Math.cos(a)).addScaledVector(b, Math.sin(a))
        pos.push(pts[i][0], pts[i][1], pts[i][2])
        ring.push(v.x, v.y, v.z)
        rad.push(piece.radius)
        tt.push(along / total)
      }
    }
    for (let i = 0; i < pts.length - 1; i++)
      for (let k = 0; k < radial; k++) {
        const a = base + i * radial + k
        const b2 = base + i * radial + ((k + 1) % radial)
        idx.push(a, a + radial, b2, b2, a + radial, b2 + radial)
      }
  }
  if (!idx.length) return null
  const g = new THREE.BufferGeometry()
  g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
  g.setAttribute("aRing", new THREE.Float32BufferAttribute(ring, 3))
  g.setAttribute("aRadius", new THREE.Float32BufferAttribute(rad, 1))
  g.setAttribute("aT", new THREE.Float32BufferAttribute(tt, 1))
  g.setIndex(idx)
  g.computeBoundingSphere()
  // The centre line's sphere: grow it by the widest the floor makes a
  // tube up close, so culling never drops a fat trace at the edge.
  if (g.boundingSphere) g.boundingSphere.radius += 0.05
  return g
}

/** Points closer than a tenth of a millimetre are one (a zero-length step
 * has no tangent). */
function dedupe(points: readonly Vec3[]): Vec3[] {
  const out: Vec3[] = []
  for (const p of points)
    if (!out.length || d2(out[out.length - 1], p) > 1e-8) out.push(p)
  return out
}

/** A normal and binormal per point, carried along without twist. */
function transportFrames(
  pts: readonly Vec3[]
): { n: THREE.Vector3; b: THREE.Vector3 }[] {
  const v = pts.map((p) => new THREE.Vector3(p[0], p[1], p[2]))
  const tangents = v.map((_, i) =>
    v[Math.min(v.length - 1, i + 1)]
      .clone()
      .sub(v[Math.max(0, i - 1)])
      .normalize()
  )
  const t0 = tangents[0]
  const seed =
    Math.abs(t0.y) < 0.9
      ? new THREE.Vector3(0, 1, 0)
      : new THREE.Vector3(1, 0, 0)
  let n = new THREE.Vector3().crossVectors(t0, seed).normalize()
  return tangents.map((t, i) => {
    if (i > 0) {
      const prev = tangents[i - 1]
      const axis = new THREE.Vector3().crossVectors(prev, t)
      const s = axis.length()
      if (s > 1e-6)
        n.applyAxisAngle(axis.normalize(), Math.atan2(s, prev.dot(t)))
      n = n.sub(t.clone().multiplyScalar(n.dot(t))).normalize()
    }
    return { n: n.clone(), b: new THREE.Vector3().crossVectors(t, n) }
  })
}

/**
 * The radius (m) a tube with `radius` draws at `distance` from a
 * perspective camera: never under `floorPx` pixels on a `viewportPx`-tall
 * view with vertical field `fovY` (rad). The vertex shader does the same
 * per vertex; this is its reference.
 */
export function flooredRadius(
  radius: number,
  floorPx: number,
  distance: number,
  fovY: number,
  viewportPx: number
): number {
  const perPx = (2 * Math.tan(fovY / 2) * distance) / Math.max(viewportPx, 1)
  return Math.max(radius, floorPx * perPx)
}

// ── the sweep ───────────────────────────────────────────────────────────────

/** How long the flow sweep takes from A to B (ms). */
export const SWEEP_MS = 1200

/**
 * The one flow sweep on a pick: a bright band from A to B over `SWEEP_MS`,
 * then nothing. `tick` says where the band's centre is (0..1 along the
 * trace, a little past either end so it enters and leaves cleanly) and
 * whether another frame is wanted; once it ends it never asks again.
 */
export class SweepClock {
  private startedAt: number | null = null

  constructor(private readonly ms = SWEEP_MS) {}

  start(now: number): void {
    this.startedAt = now
  }

  stop(): void {
    this.startedAt = null
  }

  get running(): boolean {
    return this.startedAt != null
  }

  /** The band's place, -1 when no sweep shows; `active`: draw again. */
  tick(now: number): { at: number; active: boolean } {
    if (this.startedAt == null) return { at: -1, active: false }
    const k = (now - this.startedAt) / this.ms
    if (k >= 1) {
      this.startedAt = null
      return { at: -1, active: false }
    }
    const e = 1 - (1 - Math.max(0, k)) ** 2
    return { at: -SWEEP_LEAD + e * (1 + 2 * SWEEP_LEAD), active: true }
  }
}

/** Start the sweep for a new pick - not under reduced motion, where the
 * trace just stands there. True when a frame should be asked for. */
export function startSweep(
  clock: SweepClock,
  now: number,
  reducedMotion: boolean
): boolean {
  if (reducedMotion) {
    clock.stop()
    return false
  }
  clock.start(now)
  return true
}

/** How far before A the band starts and past B it ends (share of the
 * trace). */
const SWEEP_LEAD = 0.08
