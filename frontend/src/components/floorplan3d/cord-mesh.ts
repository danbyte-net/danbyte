import * as THREE from "three"

import { roundCorners, transportFrames } from "@/lib/cord-run"

import type { Vec3 } from "./way-geometry"

/**
 * Cords as one mesh: a list of points and a bend radius in, round tubes
 * out. The one place for it, for hanging loops (loop-mesh) and for cables
 * through managers (cable-ways-3d) alike. One buffer, a run of triangles
 * per cord, so any of them can fade or be picked without building again.
 */

/** A cable's jacket: plain, not metal, with a soft highlight along it. */
export const CORD_SURFACE = { roughness: 0.45, metalness: 0 } as const

/** The turn between two rings in a bend: small enough to look round. */
export const BEND_STEP = Math.PI / 20

export interface MeshCord {
  cableId: string
  points: readonly Vec3[]
  /** Round its corners with this radius (m); without, it is drawn as its
   * points run. */
  bend?: number
  color: string
  /** Its jackets, side by side (one: a round cord), each of `radius` (m). */
  jacket: { radius: number; pitch: number; count: number }
  /** Which way is up at its ends, for jackets side by side. */
  startUp?: Vec3 | null
  endUp?: Vec3 | null
  /** Its jackets leave its ends this far apart and join further on (m). */
  apart?: readonly [number, number]
  /** Per point, instead of the jacket's radius (a taper). */
  radii?: readonly number[]
}

export interface CordMesh {
  geometry: THREE.BufferGeometry
  /** Per cord, its first index and how many. */
  ranges: { cableId: string; start: number; count: number }[]
}

/** How far from a port two jackets have joined (m). */
const JOIN_M = 0.03

/** Each jacket's line. */
function rails(t: MeshCord): readonly (readonly Vec3[])[] {
  const points = t.bend
    ? roundCorners(t.points, t.bend, 0, BEND_STEP)
    : t.points
  const { count, pitch } = t.jacket
  if (count < 2 || points.length < 2) return [points]
  const frames = transportFrames(
    points,
    t.startUp ?? [0, 1, 0],
    t.endUp ?? null
  )
  const at = [0]
  for (let i = 1; i < points.length; i++) {
    const [a, b] = [points[i - 1], points[i]]
    at.push(at[i - 1] + Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]))
  }
  const total = at[at.length - 1]
  const [startApart, endApart] = t.apart ?? [0, 0]
  const wide = (from: number, apart: number) => {
    const f = Math.min(1, from / JOIN_M)
    return apart > pitch ? (apart - pitch) * (1 - f * f * (3 - 2 * f)) : 0
  }
  return Array.from({ length: count }, (_, j) =>
    points.map((p, i): Vec3 => {
      const x = frames[i].x
      const o =
        (j - (count - 1) / 2) *
        (pitch + wide(at[i], startApart) + wide(total - at[i], endApart))
      return [p[0] + x[0] * o, p[1] + x[1] * o, p[2] + x[2] * o]
    })
  )
}

/** The cords with `sides` round; `stride` 2 draws every second point. */
export function cordMesh(
  cords: readonly MeshCord[],
  { sides, stride = 1 }: { sides: number; stride?: number }
): CordMesh | null {
  const lines = cords.map((t) =>
    rails(t).map((l) =>
      stride === 1
        ? l
        : l.filter((_, i) => i % stride === 0 || i === l.length - 1)
    )
  )
  let rings = 0
  let spans = 0
  for (const l of lines)
    for (const r of l)
      if (r.length > 1) {
        rings += r.length
        spans += r.length - 1
      }
  if (!spans) return null
  const pos = new Float32Array(rings * sides * 3)
  const nrm = new Float32Array(rings * sides * 3)
  const col = new Float32Array(rings * sides * 3)
  const idx = new Uint32Array(spans * sides * 6)
  const ring = Array.from({ length: sides }, (_, k) => {
    const a = (k / sides) * Math.PI * 2
    return [Math.cos(a), Math.sin(a)]
  })
  const color = new THREE.Color()
  const ranges: CordMesh["ranges"] = []
  let v = 0
  let f = 0
  cords.forEach((t, n) => {
    const start = f
    color.set(t.color)
    for (const line of lines[n]) {
      if (line.length < 2) continue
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
        const r = t.radii?.[i] ?? t.jacket.radius
        for (const [c, s] of ring) {
          const ox = nx * c + bx * s
          const oy = ny * c + by * s
          const oz = nz * c + bz * s
          nrm[v] = ox
          nrm[v + 1] = oy
          nrm[v + 2] = oz
          pos[v] = line[i][0] + ox * r
          pos[v + 1] = line[i][1] + oy * r
          pos[v + 2] = line[i][2] + oz * r
          col[v] = color.r
          col[v + 1] = color.g
          col[v + 2] = color.b
          v += 3
        }
      }
      for (let i = 0; i < last; i++)
        for (let k = 0; k < sides; k++) {
          const a = base + i * sides + k
          const b = base + i * sides + ((k + 1) % sides)
          idx[f] = a
          idx[f + 1] = b
          idx[f + 2] = a + sides
          idx[f + 3] = b
          idx[f + 4] = b + sides
          idx[f + 5] = a + sides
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
