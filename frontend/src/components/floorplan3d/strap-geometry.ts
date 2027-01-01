import * as THREE from "three"

import type { Strap } from "./tray-lay"

/** A hook-and-loop band (m): how wide, how thick, and its rounded edge. */
const WIDE_M = 0.016
const THICK_M = 0.002
const EDGE_M = 0.0008
/** Its end lies over itself on top, from and to these angles. */
const LAP: readonly [number, number] = [0.3 * Math.PI, 0.72 * Math.PI]
const AROUND = 36

/** Where the band goes round: an angle, and how thick it is there. */
const STATIONS: readonly (readonly [angle: number, thick: number])[] = (() => {
  const [from, to] = LAP
  const step = (2 * Math.PI) / AROUND
  const out: [number, number][] = []
  for (let i = 0; i < AROUND; i++) {
    const a = i * step
    if (Math.abs(a - from) < step / 2 || Math.abs(a - to) < step / 2) continue
    out.push([a, a > from && a < to ? 2 * THICK_M : THICK_M])
  }
  // The step at each end of the overlap.
  out.push([from, THICK_M], [from + 1e-4, 2 * THICK_M])
  out.push([to - 1e-4, 2 * THICK_M], [to, THICK_M])
  return out.sort((a, b) => a[0] - b[0])
})()

/** Over its width: how far from the middle, how far inside its outer face,
 * and how much its surface leans to that side. `null`: on the cables. */
const PROFILE: readonly (readonly [
  across: number,
  inside: number | null,
  lean: number,
])[] = [
  [-WIDE_M / 2, null, -1],
  [-WIDE_M / 2, EDGE_M, -0.9],
  [-WIDE_M / 2 + EDGE_M, 0, -0.3],
  [WIDE_M / 2 - EDGE_M, 0, 0.3],
  [WIDE_M / 2, EDGE_M, 0.9],
  [WIDE_M / 2, null, 1],
]

/** All bands as one mesh, each tight round its cables. */
export function strapGeometry(straps: readonly Strap[]): THREE.BufferGeometry {
  const [n, m] = [STATIONS.length, PROFILE.length]
  const position = new Float32Array(straps.length * n * m * 3)
  const normal = new Float32Array(position.length)
  const index = new Uint32Array(straps.length * n * (m - 1) * 6)
  let at = 0
  let ix = 0
  straps.forEach(({ at: mid, u, cables }, s) => {
    // Left of the way it runs, as the cables are counted.
    const left = [-u[1], u[0]]
    const first = s * n * m
    STATIONS.forEach(([angle, thick], j) => {
      const [c, up] = [Math.cos(angle), Math.sin(angle)]
      // The cable that reaches furthest this way holds the band here.
      let far = -Infinity
      let [x, y] = [0, 0]
      for (const [cx, cy, r] of cables) {
        const reach = cx * c + cy * up + r
        if (reach <= far) continue
        far = reach
        x = cx + r * c
        y = cy + r * up
      }
      PROFILE.forEach(([across, inside, lean], k) => {
        const out = inside === null ? 0 : thick - inside
        const [px, py] = [x + c * out, y + up * out]
        const flat = Math.sqrt(1 - lean * lean)
        position[at] = mid[0] + left[0] * px + u[0] * across
        position[at + 1] = mid[1] + py
        position[at + 2] = mid[2] + left[1] * px + u[1] * across
        normal[at] = left[0] * c * flat + u[0] * lean
        normal[at + 1] = up * flat
        normal[at + 2] = left[1] * c * flat + u[1] * lean
        at += 3
        if (k === m - 1) return
        const a = first + j * m + k
        const b = first + ((j + 1) % n) * m + k
        index.set([a, a + 1, b, b, a + 1, b + 1], ix)
        ix += 6
      })
    })
  })
  const out = new THREE.BufferGeometry()
  out.setAttribute("position", new THREE.BufferAttribute(position, 3))
  out.setAttribute("normal", new THREE.BufferAttribute(normal, 3))
  out.setIndex(new THREE.BufferAttribute(index, 1))
  out.computeBoundingSphere()
  return out
}
