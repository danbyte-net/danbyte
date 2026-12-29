import * as THREE from "three"

import { transportFrames } from "@/lib/cord-run"

import type { DrawnLoop } from "./cable-loops"
import type { Vec3 } from "./way-geometry"

/**
 * The mesh of a rack's hanging cords (cable-loops-3d): every cord a tube -
 * a fibre cord its two jackets - in one buffer, a run of triangles per cord,
 * so any of them can fade without building anything again. And the pointer
 * test against them: boxes first, then the cord's own line, never the
 * triangles.
 */

/** The pieces of a cord: enough that no two meet at a visible corner. */
export const LOOP_SEGMENTS = 36

/** How the cords are drawn, by their size on the screen: every point and
 * round, or every second one with fewer sides. */
export type LoopLevel = "fine" | "coarse"
const LEVEL: Record<LoopLevel, { stride: number; radial: number }> = {
  fine: { stride: 1, radial: 8 },
  coarse: { stride: 2, radial: 5 },
}

/** A patch cord's thickness (m), to judge its size by. */
const CORD_M = 0.006
/** From how many pixels thick a cord is drawn fine, and below how many
 * coarse again: apart, so it does not switch to and fro. */
const FINE_PX = 2.5
const COARSE_PX = 2

/** The level for cords this many pixels per metre large. */
export function loopLevel(pxPerM: number, now: LoopLevel): LoopLevel {
  return CORD_M * pxPerM >= (now === "fine" ? COARSE_PX : FINE_PX)
    ? "fine"
    : "coarse"
}

/** A cord to draw: a loop with its jackets. */
export interface LoopTube extends DrawnLoop {
  cableId: string
  /** The jackets side by side (one: a round cord). */
  jacket: { radius: number; pitch: number; count: number }
  startUp: Vec3 | null
  endUp: Vec3 | null
  /** Drawn without its plug at the end: a fibre cord's jackets then leave
   * the port apart (m) and join a little further on. */
  apart: [number, number]
}

/** How far from a port the two jackets have joined (m). */
const JOIN_M = 0.03

export interface LoopMesh {
  geometry: THREE.BufferGeometry
  /** Per cord, its first index and how many. */
  ranges: { cableId: string; start: number; count: number }[]
}

/** Each jacket's line. */
function rails(t: LoopTube): Vec3[][] {
  const { count, pitch } = t.jacket
  if (count < 2) return [t.points]
  const frames = transportFrames(t.points, t.startUp ?? [0, 1, 0], t.endUp)
  const at = [0]
  for (let i = 1; i < t.points.length; i++) {
    const [a, b] = [t.points[i - 1], t.points[i]]
    at.push(at[i - 1] + Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]))
  }
  const total = at[at.length - 1]
  const wide = (from: number, apart: number) => {
    const f = Math.min(1, from / JOIN_M)
    return apart > pitch ? (apart - pitch) * (1 - f * f * (3 - 2 * f)) : 0
  }
  return Array.from({ length: count }, (_, j) =>
    t.points.map((p, i): Vec3 => {
      const x = frames[i].x
      const o =
        (j - (count - 1) / 2) *
        (pitch + wide(at[i], t.apart[0]) + wide(total - at[i], t.apart[1]))
      return [p[0] + x[0] * o, p[1] + x[1] * o, p[2] + x[2] * o]
    })
  )
}

export function buildLoopMesh(
  tubes: readonly LoopTube[],
  level: LoopLevel
): LoopMesh | null {
  const { stride, radial } = LEVEL[level]
  const lines = tubes.map((t) =>
    rails(t).map((l) =>
      stride === 1
        ? l
        : l.filter((_, i) => i % stride === 0 || i === l.length - 1)
    )
  )
  let rings = 0
  let spans = 0
  for (const l of lines)
    for (const r of l) {
      rings += r.length
      spans += r.length - 1
    }
  if (!spans) return null
  const pos = new Float32Array(rings * radial * 3)
  const nrm = new Float32Array(rings * radial * 3)
  const col = new Float32Array(rings * radial * 3)
  const idx = new Uint32Array(spans * radial * 6)
  const ring = Array.from({ length: radial }, (_, k) => {
    const a = (k / radial) * Math.PI * 2
    return [Math.cos(a), Math.sin(a)]
  })
  const color = new THREE.Color()
  const ranges: LoopMesh["ranges"] = []
  let v = 0
  let f = 0
  tubes.forEach((t, n) => {
    const start = f
    color.set(t.color)
    for (const line of lines[n]) {
      const base = v / 3
      let nx = 0
      let ny = 0
      let nz = 0
      const last = line.length - 1
      for (let i = 0; i <= last; i++) {
        const a = line[Math.max(0, i - 1)]
        const b = line[Math.min(last, i + 1)]
        let tx = b[0] - a[0]
        let ty = b[1] - a[1]
        let tz = b[2] - a[2]
        const tl = Math.hypot(tx, ty, tz) || 1
        tx /= tl
        ty /= tl
        tz /= tl
        if (i === 0) {
          // Any way off the line.
          if (Math.abs(ty) < 0.9) ny = 1
          else nx = 1
        }
        // Kept square to the line as it turns, so the tube never twists.
        const d = nx * tx + ny * ty + nz * tz
        nx -= tx * d
        ny -= ty * d
        nz -= tz * d
        const nl = Math.hypot(nx, ny, nz) || 1
        nx /= nl
        ny /= nl
        nz /= nl
        const bx = ty * nz - tz * ny
        const by = tz * nx - tx * nz
        const bz = tx * ny - ty * nx
        for (const [c, s] of ring) {
          const ox = nx * c + bx * s
          const oy = ny * c + by * s
          const oz = nz * c + bz * s
          nrm[v] = ox
          nrm[v + 1] = oy
          nrm[v + 2] = oz
          pos[v] = line[i][0] + ox * t.jacket.radius
          pos[v + 1] = line[i][1] + oy * t.jacket.radius
          pos[v + 2] = line[i][2] + oz * t.jacket.radius
          col[v] = color.r
          col[v + 1] = color.g
          col[v + 2] = color.b
          v += 3
        }
      }
      for (let i = 0; i < last; i++)
        for (let k = 0; k < radial; k++) {
          const a = base + i * radial + k
          const b = base + i * radial + ((k + 1) % radial)
          idx[f] = a
          idx[f + 1] = b
          idx[f + 2] = a + radial
          idx[f + 3] = b
          idx[f + 4] = b + radial
          idx[f + 5] = a + radial
          f += 6
        }
    }
    ranges.push({ cableId: t.cableId, start, count: f - start })
  })
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute("position", new THREE.BufferAttribute(pos, 3))
  geometry.setAttribute("normal", new THREE.BufferAttribute(nrm, 3))
  geometry.setAttribute("color", new THREE.BufferAttribute(col, 3))
  geometry.setIndex(new THREE.BufferAttribute(idx, 1))
  geometry.computeBoundingSphere()
  return { geometry, ranges }
}

/** How a cord is drawn, and its material: solid, faded, or faded less (the
 * selected port's, while the ports come first). */
export type LoopLook = 0 | 1 | 2

/** What decides a cord's look (cable-loops-3d). */
export interface LoopFocus {
  /** Every cord is see-through (Ghost, a cable lit, the ports first). */
  all: boolean
  /** The cords in front of the pointed or selected device. */
  covering: ReadonlySet<string>
  /** The cords that stay: under the pointer, or at the port under it. */
  stay: readonly (string | null | undefined)[]
  /** Faded less than the rest. */
  followed: string | null
}

export function loopLook(cableId: string, f: LoopFocus): LoopLook {
  if (cableId === f.followed) return 2
  if (f.all) return 1
  return f.covering.has(cableId) && !f.stay.includes(cableId) ? 1 : 0
}

/** The cords' draw groups, neighbours of one look together. */
export function loopGroups(
  ranges: LoopMesh["ranges"],
  look: (cableId: string) => LoopLook
): { start: number; count: number; material: LoopLook }[] {
  const out: { start: number; count: number; material: LoopLook }[] = []
  for (const r of ranges) {
    const material = look(r.cableId)
    const last = out[out.length - 1]
    if (out.length && last.material === material) last.count += r.count
    else out.push({ start: r.start, count: r.count, material })
  }
  return out
}

/** A cord's box, for the pointer test and for what it hangs in front of. */
export function loopBoxes(tubes: readonly DrawnLoop[]): THREE.Box3[] {
  const p = new THREE.Vector3()
  return tubes.map((t) => {
    const b = new THREE.Box3()
    for (const q of t.points) b.expandByPoint(p.set(q[0], q[1], q[2]))
    return b.expandByScalar(t.radius + PICK_PAD_M)
  })
}

/** Around a cord that still counts as on it (m): a fibre cord is thin. */
const PICK_PAD_M = 0.0006

const _hit = new THREE.Vector3()
const _onRay = new THREE.Vector3()
const _onCord = new THREE.Vector3()
const _a = new THREE.Vector3()
const _b = new THREE.Vector3()

/** The nearest cord on `ray` (the cords' frame), where the ray meets it. */
export function pickLoop(
  tubes: readonly DrawnLoop[],
  boxes: readonly THREE.Box3[],
  ray: THREE.Ray
): { index: number; point: THREE.Vector3 } | null {
  let best = Infinity
  let index = -1
  for (let n = 0; n < tubes.length; n++) {
    if (!ray.intersectBox(boxes[n], _hit)) continue
    if (_hit.distanceTo(ray.origin) > best) continue
    const { points, radius } = tubes[n]
    const r2 = (radius + PICK_PAD_M) ** 2
    for (let i = 1; i < points.length; i++) {
      _a.fromArray(points[i - 1])
      _b.fromArray(points[i])
      const d2 = ray.distanceSqToSegment(_a, _b, _onRay, _onCord)
      if (d2 > r2) continue
      const at = _onRay.distanceTo(ray.origin) - radius
      if (at < best) {
        best = at
        index = n
      }
    }
  }
  return index < 0 ? null : { index, point: ray.at(best, new THREE.Vector3()) }
}
