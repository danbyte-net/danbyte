import * as THREE from "three"

/**
 * Clip planes measured from the scene (camera-rig.tsx): the boxes of
 * everything drawn, and the orthographic camera's planes fitted around
 * them. Unit-tested in camera-clip.test.ts.
 */

type V3 = [number, number, number]

const _box = new THREE.Box3()
const _fwd = new THREE.Vector3()
const _pos = new THREE.Vector3()

/**
 * Every visible mesh's world box - floors, zones and walls too, which turn
 * off raycasting so they don't take clicks. `skip` (the pivot marker) is
 * left out. A box is never smaller than its surface, so a plane kept
 * outside it never cuts what it holds.
 */
export function forEachVisibleBox(
  scene: THREE.Object3D,
  skip: THREE.Object3D | null,
  fn: (box: THREE.Box3) => void
): void {
  scene.traverseVisible((o) => {
    if (!(o instanceof THREE.Mesh) || o === skip) return
    // Instances spread over the whole room (the trays) bring boxes of their
    // own: one box round them all would hold the camera itself.
    const own = o.userData.boxes as THREE.Box3[] | undefined
    if (own) {
      for (const b of own) fn(_box.copy(b).applyMatrix4(o.matrixWorld))
      return
    }
    const inst = o instanceof THREE.InstancedMesh ? o : null
    if (inst && !inst.boundingBox) inst.computeBoundingBox()
    const g = o.geometry as THREE.BufferGeometry
    if (!inst && !g.boundingBox) g.computeBoundingBox()
    const box = inst ? inst.boundingBox : g.boundingBox
    if (!box || box.isEmpty()) return
    fn(_box.copy(box).applyMatrix4(o.matrixWorld))
  })
}

/** The nearest and furthest depth of the box `min`-`max` along the unit
 * sight line `fwd` from `from`. Negative: behind it. */
export function boxDepthRange(
  min: V3,
  max: V3,
  from: V3,
  fwd: V3
): [number, number] {
  let c = 0
  let e = 0
  for (let i = 0; i < 3; i++) {
    c += ((min[i] + max[i]) / 2 - from[i]) * fwd[i]
    e += (Math.abs(fwd[i]) * (max[i] - min[i])) / 2
  }
  return [c - e, c + e]
}

/**
 * An orthographic camera's planes for a scene spanning `range` in depth:
 * a margin of a quarter of the span either side (a millimetre at least, so
 * a flat face seen straight on keeps a slab). Its depth is linear, so the
 * near plane may sit behind the camera at no cost in precision - an orbit
 * that swings the camera into the model still draws all of it.
 *
 * With the camera's current planes in `now`, null while they still hold
 * the range and aren't more than a few times wider: the depth mapping
 * doesn't shift on every frame of a drag.
 */
export function orthoClip(
  range: [number, number],
  now?: [number, number]
): [number, number] | null {
  const [lo, hi] = range
  const span = Math.max(hi - lo, 0)
  const pad = Math.max(span * 0.25, 1e-3)
  if (now) {
    const [n, f] = now
    const holds = n <= lo - pad * 0.25 && f >= hi + pad * 0.25
    if (holds && f - n <= (span + 2 * pad) * 4) return null
  }
  return [lo - pad, hi + pad]
}

/**
 * Fit an orthographic camera's near and far planes to everything visible
 * in `scene` (but `skip`). A face view's planes held the model as seen
 * straight on; an orbit about a point on its front swung the camera nearer
 * its far side, past the near plane, and the model's walls were cut away.
 * True when the planes changed (the projection is updated).
 */
export function fitOrthoClip(
  cam: THREE.OrthographicCamera,
  scene: THREE.Object3D,
  skip: THREE.Object3D | null = null
): boolean {
  cam.updateMatrixWorld()
  cam.getWorldDirection(_fwd)
  cam.getWorldPosition(_pos)
  const from: V3 = [_pos.x, _pos.y, _pos.z]
  const fwd: V3 = [_fwd.x, _fwd.y, _fwd.z]
  let lo = Infinity
  let hi = -Infinity
  forEachVisibleBox(scene, skip, (b) => {
    const [a, z] = boxDepthRange(
      [b.min.x, b.min.y, b.min.z],
      [b.max.x, b.max.y, b.max.z],
      from,
      fwd
    )
    if (a < lo) lo = a
    if (z > hi) hi = z
  })
  if (!(hi >= lo) || !Number.isFinite(lo) || !Number.isFinite(hi)) return false
  const next = orthoClip([lo, hi], [cam.near, cam.far])
  if (!next) return false
  ;[cam.near, cam.far] = next
  cam.updateProjectionMatrix()
  return true
}
