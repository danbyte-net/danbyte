import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { cableEntry, insidePorts } from "./inside-ports"

/** An empty as the exporter writes it: its arrow is its +Y. */
function empty(
  name: string,
  at: [number, number, number],
  out: [number, number, number]
) {
  const o = new THREE.Object3D()
  o.userData.gltfName = name
  o.position.set(...at)
  o.quaternion.setFromUnitVectors(
    new THREE.Vector3(0, 1, 0),
    new THREE.Vector3(...out)
  )
  return o
}

function box(
  name: string,
  size: [number, number, number],
  at: [number, number, number]
) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(...size))
  m.userData.gltfName = name
  m.position.set(...at)
  return m
}

/** A camera 100 mm across, its back at -Z and its jack in the middle. */
function camera(...holes: THREE.Object3D[]) {
  const root = new THREE.Group()
  root.add(
    box("part:Cover", [0.1, 0.1, 0.06], [0, 0, 0]),
    empty("port:eth0", [0, 0.01, 0], [0, 0, 1]),
    ...holes
  )
  return root
}

const BACK = new THREE.Vector3(0, 0, -1)
const at = (m: THREE.Matrix4 | null) =>
  new THREE.Vector3().setFromMatrixPosition(m!)
const way = (m: THREE.Matrix4 | null) =>
  new THREE.Vector3().setFromMatrixColumn(m!, 2)

describe("a port inside the body", () => {
  it("is inside while the cover is on, and out when a view takes it off", () => {
    const root = camera()
    expect([...insidePorts(root)]).toEqual(["eth0"])
    const open = {
      id: "open",
      name: "Open",
      move: [{ part: "Cover", hide: true }],
    }
    expect(insidePorts(root, open).size).toBe(0)
  })

  it("is not a jack set back in a switch's front", () => {
    const root = new THREE.Group()
    // A cage 12 mm deep: walls round it, open to the front.
    root.add(
      box("", [0.4, 0.04, 0.2], [0, 0, -0.112]),
      box("", [0.18, 0.04, 0.012], [-0.1, 0, -0.006]),
      box("", [0.18, 0.04, 0.012], [0.1, 0, -0.006]),
      empty("port:1", [0, 0, -0.011], [0, 0, 1])
    )
    expect(insidePorts(root).size).toBe(0)
  })
})

describe("where its cable comes out", () => {
  const back = empty("pass:cable:1", [0.02, 0, -0.03], [0, 0, -1])
  const side = empty("pass:cable:2", [0, -0.05, 0], [0, -1, 0])

  it("is the hole in the back, before one at the side", () => {
    const m = cableEntry(camera(side, back), "eth0", BACK)
    expect(at(m).distanceTo(back.position)).toBeLessThan(1e-6)
    expect(way(m).z).toBeCloseTo(-1)
  })
  it("is the one at the side when that is all there is", () => {
    const m = cableEntry(camera(side), "eth0", BACK)
    expect(at(m).distanceTo(side.position)).toBeLessThan(1e-6)
    expect(way(m).y).toBeCloseTo(-1)
  })
  it.each(["pass:rear", "pass:side"])("takes an older model's %s", (name) => {
    const old = empty(name, [0.01, 0, -0.03], [0, 0, -1])
    const m = cableEntry(camera(old), "eth0", BACK)
    expect(at(m).distanceTo(old.position)).toBeLessThan(1e-6)
  })
  it("is the back right behind the port without one, never a gasket", () => {
    const gasket = empty("pass:gasket1", [0.03, 0, 0], [0, 0, -1])
    const p = at(cableEntry(camera(gasket), "eth0", BACK))
    expect(p.toArray().map((c) => Math.round(c * 1000))).toEqual([0, 10, -30])
  })
  it("is unknown for a port the model doesn't have", () => {
    expect(cableEntry(camera(), "eth9", BACK)).toBeNull()
  })
})
