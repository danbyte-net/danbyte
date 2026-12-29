import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { tailCut, trimTail } from "./cord-tail"

/** A plug: a boot to 29 mm, then a 6.1 mm jacket to its empty at 69 mm. */
function plug() {
  const mat = new THREE.MeshStandardMaterial({ name: "CABLE" })
  const tube = (r: number, from: number, to: number) => {
    const g = new THREE.CylinderGeometry(r, r, to - from, 8)
    g.rotateX(Math.PI / 2)
    g.translate(0, 0, (from + to) / 2)
    return new THREE.Mesh(g, mat)
  }
  const root = new THREE.Group()
  const jacket = tube(0.00305, 0.029, 0.069)
  root.add(tube(0.004, 0.01, 0.029), jacket)
  return { root, jacket }
}

const CABLE = {
  profile: "round" as const,
  jacket_mm: 6.1,
  pitch_mm: null,
  min_bend_mm: 25,
}

describe("a cord's tail", () => {
  it("ends just past the boot", () => {
    const { root, jacket } = plug()
    const empty = new THREE.Matrix4().setPosition(0, 0, 0.069)
    const cut = tailCut(root, empty, CABLE)!
    expect(cut).toBeCloseTo(0.0305, 5)
    const short = trimTail(jacket.geometry, new THREE.Matrix4(), cut)
    short.computeBoundingBox()
    expect(short.boundingBox!.max.z).toBeCloseTo(0.0305, 5)
    // The part's own geometry is shared: never changed.
    jacket.geometry.computeBoundingBox()
    expect(jacket.geometry.boundingBox!.max.z).toBeCloseTo(0.069, 5)
  })

  it("is left alone when it leaves at an angle", () => {
    const empty = new THREE.Matrix4()
      .makeRotationX(0.5)
      .setPosition(0, 0, 0.069)
    expect(tailCut(plug().root, empty, CABLE)).toBeNull()
  })
})
