import * as THREE from "three"

import { jacketCount } from "@/lib/cord-run"
import type { CordCable } from "@/lib/port-plugs"
import { recolourChannel } from "@/lib/fibre-colours"

/**
 * A cord part's straight tail: the stretch of bare jacket between its boot
 * (for a fibre cord, where its two jackets have joined) and its `cable`
 * empty. A hanging loop leaves the boot, not 4 cm further out, so the tail
 * is taken in to `TAIL_KEEP_M` (floorplan3d/port-plugs). Works on any part
 * with a `cable:` block whose tail runs straight along +Z.
 */

/** Jacket left past the boot (m). */
const TAIL_KEEP_M = 0.0015
/** A shorter tail is left as it is (m). */
const TAIL_MIN_M = 0.003
const TOLERANCE_M = 0.00008

const _v = new THREE.Vector3()

function eachJacketVertex(
  scene: THREE.Object3D,
  fn: (v: THREE.Vector3, i: number, mesh: THREE.Mesh) => void
) {
  scene.updateMatrixWorld(true)
  const inv = new THREE.Matrix4().copy(scene.matrixWorld).invert()
  const m = new THREE.Matrix4()
  scene.traverse((o) => {
    if (!(o instanceof THREE.Mesh) || !isJacket(o)) return
    const pos = (o.geometry as THREE.BufferGeometry).getAttribute("position")
    m.multiplyMatrices(inv, o.matrixWorld)
    for (let i = 0; i < pos.count; i++)
      fn(_v.fromBufferAttribute(pos, i).applyMatrix4(m), i, o)
  })
}

function isJacket(mesh: THREE.Mesh): boolean {
  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
  return mats.some((mat) => {
    const c = recolourChannel(mat.name)
    return c === "cable" || c === "fibre"
  })
}

const cuts = new WeakMap<THREE.Object3D, number | null>()

/** Where the tail of a cord part is cut (z in the part's frame, m), or null
 * when it has none to take in. `empty` is its `cable` empty's matrix. */
export function tailCut(
  scene: THREE.Object3D,
  empty: THREE.Matrix4,
  cable: CordCable | null
): number | null {
  if (!cable) return null
  const known = cuts.get(scene)
  if (known !== undefined) return known
  const cut = findCut(scene, empty, cable)
  cuts.set(scene, cut)
  return cut
}

function findCut(
  scene: THREE.Object3D,
  empty: THREE.Matrix4,
  cable: CordCable
): number | null {
  const e = empty.elements
  // Only a tail that runs straight out of the port.
  if (e[10] / Math.hypot(e[8], e[9], e[10]) < 0.999) return null
  const [x, y, z] = [e[12], e[13], e[14]]
  const r = cable.jacket_mm / 2000
  const half =
    ((cable.pitch_mm ?? cable.jacket_mm) * (jacketCount(cable) - 1)) / 2000
  let boot = -Infinity
  eachJacketVertex(scene, (v) => {
    if (
      v.z > boot &&
      (Math.abs(v.x - x) > half + r + TOLERANCE_M ||
        Math.abs(v.y - y) > r + TOLERANCE_M)
    )
      boot = v.z
  })
  if (!Number.isFinite(boot)) return null
  const cut = boot + TAIL_KEEP_M
  return z - cut > TAIL_MIN_M ? cut : null
}

const trimmed = new WeakMap<THREE.BufferGeometry, THREE.BufferGeometry>()

/** A part's mesh with everything past `cut` (z in the part's frame, m)
 * taken in to it; `local` is the mesh's matrix in that frame. One copy per
 * geometry, freed with it. */
export function trimTail(
  geometry: THREE.BufferGeometry,
  local: THREE.Matrix4,
  cut: number
): THREE.BufferGeometry {
  const have = trimmed.get(geometry)
  if (have) return have
  const pos = geometry.getAttribute("position")
  const back = new THREE.Matrix4().copy(local).invert()
  const at = new Float32Array(pos.count * 3)
  let moved = false
  for (let i = 0; i < pos.count; i++) {
    _v.fromBufferAttribute(pos, i).applyMatrix4(local)
    if (_v.z > cut) {
      _v.z = cut
      moved = true
    }
    _v.applyMatrix4(back).toArray(at, i * 3)
  }
  let out = geometry
  if (moved) {
    out = geometry.clone()
    out.setAttribute("position", new THREE.BufferAttribute(at, 3))
    out.computeBoundingBox()
    out.computeBoundingSphere()
  }
  trimmed.set(geometry, out)
  return out
}
