import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { faceCamera } from "@/lib/face-camera"
import type { V3 } from "@/lib/face-camera"
import { MODEL_MAX_POLAR, orbitLimited } from "./camera-nav"
import { boxDepthRange, fitOrthoClip, orthoClip } from "./camera-clip"

/** A 1U box as the viewer fits it: standing on the origin, front on -Z. */
const SIZE: V3 = [0.482, 0.044, 0.6]

function viewerScene() {
  const scene = new THREE.Scene()
  const body = new THREE.Mesh(
    new THREE.BoxGeometry(...SIZE),
    new THREE.MeshBasicMaterial()
  )
  body.position.set(0, SIZE[1] / 2, 0)
  scene.add(body)
  scene.updateMatrixWorld(true)
  return { scene, body }
}

/** The front face view, as viewer-stage frames it. */
function frontCamera() {
  const fc = faceCamera(SIZE, "front", 2)
  const cam = new THREE.OrthographicCamera(-200, 200, 100, -100)
  cam.position.set(...fc.position)
  cam.up.set(...fc.up)
  cam.lookAt(...fc.target)
  cam.near = fc.near
  cam.far = fc.far
  cam.updateProjectionMatrix()
  cam.updateMatrixWorld()
  return { cam, target: fc.target }
}

/** Orbit as the rig's left-drag does, about a pivot clicked on the front. */
function orbit(cam: THREE.OrthographicCamera, target: V3, yaw: number) {
  const pivot: V3 = [SIZE[0] / 2 - 0.01, SIZE[1] / 2, -SIZE[2] / 2]
  const r = orbitLimited(
    [cam.position.x, cam.position.y, cam.position.z],
    target,
    pivot,
    yaw,
    0.3,
    { maxPolar: MODEL_MAX_POLAR }
  )
  cam.position.set(...r.cam)
  cam.lookAt(...r.target)
  cam.updateMatrixWorld()
}

/** Every corner of the body between the camera's clip planes. */
function wholeInDepth(cam: THREE.OrthographicCamera, body: THREE.Mesh) {
  const fwd = cam.getWorldDirection(new THREE.Vector3())
  const box = new THREE.Box3().setFromObject(body)
  const [lo, hi] = boxDepthRange(
    [box.min.x, box.min.y, box.min.z],
    [box.max.x, box.max.y, box.max.z],
    [cam.position.x, cam.position.y, cam.position.z],
    [fwd.x, fwd.y, fwd.z]
  )
  return lo >= cam.near && hi <= cam.far
}

describe("orthographic face views keep the whole model between the clip planes", () => {
  // The walls that vanished: the front view's planes hug the box as seen
  // straight on. Orbit about a point clicked on the front and the camera
  // swings nearer to the box's far side - its walls crossed the near plane
  // and were cut away, the inside showing only the few parts behind it.
  it("loses the body after an orbit with the face camera's own planes", () => {
    const { scene, body } = viewerScene()
    const { cam, target } = frontCamera()
    expect(wholeInDepth(cam, body)).toBe(true)
    orbit(cam, target, Math.PI * 0.8)
    expect(wholeInDepth(cam, body)).toBe(false)
    // Fitted to the scene, the planes hold it again - whatever the angle.
    fitOrthoClip(cam, scene)
    expect(wholeInDepth(cam, body)).toBe(true)
    const frustum = new THREE.Frustum().setFromProjectionMatrix(
      new THREE.Matrix4().multiplyMatrices(
        cam.projectionMatrix,
        cam.matrixWorldInverse
      )
    )
    expect(frustum.intersectsObject(body)).toBe(true)
  })

  it("holds the body at every orbit angle", () => {
    const { scene, body } = viewerScene()
    const { cam, target } = frontCamera()
    for (let i = 1; i <= 24; i++) {
      orbit(cam, target, Math.PI / 6)
      fitOrthoClip(cam, scene)
      expect(wholeInDepth(cam, body)).toBe(true)
    }
  })

  it("ignores hidden objects and the ones it is told to skip", () => {
    const { scene, body } = viewerScene()
    const far = new THREE.Mesh(
      new THREE.BoxGeometry(1, 1, 1),
      new THREE.MeshBasicMaterial()
    )
    far.position.set(0, 0, 500)
    far.visible = false
    const marker = far.clone()
    marker.visible = true
    scene.add(far, marker)
    scene.updateMatrixWorld(true)
    const { cam } = frontCamera()
    fitOrthoClip(cam, scene, marker)
    expect(cam.far).toBeLessThan(10)
    expect(wholeInDepth(cam, body)).toBe(true)
  })

  it("leaves the planes alone with nothing to draw", () => {
    const { cam } = frontCamera()
    const before = [cam.near, cam.far]
    expect(fitOrthoClip(cam, new THREE.Scene())).toBe(false)
    expect([cam.near, cam.far]).toEqual(before)
  })
})

describe("boxDepthRange and orthoClip", () => {
  it("measures a box's depth along the sight line", () => {
    expect(boxDepthRange([-1, -1, 4], [1, 1, 6], [0, 0, 0], [0, 0, 1])).toEqual(
      [4, 6]
    )
    // Looking along the diagonal of the XZ plane.
    const s = Math.SQRT1_2
    const [lo, hi] = boxDepthRange([-1, 0, -1], [1, 0, 1], [0, 0, 0], [s, 0, s])
    expect(lo).toBeCloseTo(-Math.SQRT2)
    expect(hi).toBeCloseTo(Math.SQRT2)
  })

  it("pads the range, and may reach behind the camera", () => {
    const [near, far] = orthoClip([-2, 2])!
    expect(near).toBeLessThan(-2)
    expect(far).toBeGreaterThan(2)
    // A flat face seen straight on still gets a slab of depth.
    const [n2, f2] = orthoClip([3, 3])!
    expect(f2 - n2).toBeGreaterThan(0)
  })

  it("keeps planes that still hold the range, refits ones that don't", () => {
    expect(orthoClip([1, 2], [0.5, 2.5])).toBeNull()
    // Cutting into the range, or far wider than it: fitted afresh.
    expect(orthoClip([1, 2], [1.2, 2.5])).not.toBeNull()
    expect(orthoClip([1, 2], [-50, 50])).not.toBeNull()
  })
})
