import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { openingFromExtras } from "@/lib/model-studio"
import { parseAnchor } from "@/lib/model-assembly"

import cases from "./model-generated.cases.json"
import { anchorNames, assembleModel, namedNodes } from "./model-assembly"
import { findLeds } from "./led-binding"
import { buildGeneratedModel, isGeneratedDoc } from "./model-generated"
import type { GeneratedModelDoc } from "./model-generated"

// The server's real layouts (api.model_generated_cases).
const doc = (k: keyof typeof cases) => cases[k] as unknown as GeneratedModelDoc

function portNodes(root: THREE.Object3D) {
  const out = new Map<string, THREE.Object3D>()
  for (const [name, node] of namedNodes(root)) {
    const a = parseAnchor(name)
    if (a?.kind === "port") out.set(a.name, node)
  }
  return out
}

const v = (o: THREE.Object3D, local: [number, number, number]) =>
  new THREE.Vector3(...local).applyMatrix4(o.matrixWorld)

describe("buildGeneratedModel", () => {
  it("recognises a layout", () => {
    expect(isGeneratedDoc(doc("panel24"))).toBe(true)
    expect(isGeneratedDoc({ boxes: [] })).toBe(false)
    expect(isGeneratedDoc(null)).toBe(false)
  })

  it("names a port: empty per opening, as a scanned model does", () => {
    const d = doc("panel24")
    const root = buildGeneratedModel(d)
    const ports = portNodes(root)
    expect(ports.size).toBe(48)
    for (const [name, p] of Object.entries(d.ports)) {
      const node = ports.get(name)!
      const at = v(node, [0, 0, 0])
      expect(at.distanceTo(new THREE.Vector3(...p.p))).toBeLessThan(1e-9)
      // Local +Y points out of the port; local X along its width.
      const out = new THREE.Vector3(0, 1, 0).transformDirection(
        node.matrixWorld
      )
      expect(out.distanceTo(new THREE.Vector3(...p.n))).toBeLessThan(1e-9)
      const across = new THREE.Vector3(1, 0, 0).transformDirection(
        node.matrixWorld
      )
      expect(across.distanceTo(new THREE.Vector3(...p.u))).toBeLessThan(1e-9)
      // The opening's size rides as the export spec's extras.
      expect(openingFromExtras(node.userData)).toEqual({
        w: p.s[0],
        h: p.s[1],
        r: 0,
      })
    }
    expect(ports.get("1")!.userData.portKind).toBe("front-port")
  })

  it("has the box the server worked the ports out against", () => {
    for (const k of ["panel24", "switch8", "insert3", "lc6"] as const) {
      const d = doc(k)
      const box = new THREE.Box3().setFromObject(buildGeneratedModel(d))
      expect(box.min.toArray().map((x) => +x.toFixed(6) + 0)).toEqual(d.box[0])
      expect(box.max.toArray().map((x) => +x.toFixed(6) + 0)).toEqual(d.box[1])
    }
  })

  it("merges its parts into a mesh per material", () => {
    const root = buildGeneratedModel(doc("panel24"))
    const direct = root.children.filter((c) => c instanceof THREE.Mesh)
    const mats = new Set(doc("panel24").boxes.map((b) => b[0]))
    expect(direct.length).toBe(mats.size)
  })

  it("is the same every time", () => {
    const a = buildGeneratedModel(doc("switch8"))
    const b = buildGeneratedModel(doc("switch8"))
    const pose = (r: THREE.Object3D) =>
      [...namedNodes(r)].map(([n, o]) => [n, ...o.position.toArray()])
    expect(pose(a)).toEqual(pose(b))
  })

  it("lights carry the LED material, one mesh each", () => {
    const d = doc("switch8")
    const leds = findLeds(buildGeneratedModel(d))
    expect(leds.map((l) => l.name).sort()).toEqual(
      Object.keys(d.leds ?? {}).sort()
    )
    expect(leds.find((l) => l.name === "port:Gi1/0/1")).toBeTruthy()
    for (const l of leds) {
      expect(l.meshes).toHaveLength(1)
      expect((l.meshes[0].material as THREE.Material).name).toBe("LED")
    }
  })

  it("an insert lands in slot 2 and its plate hides", () => {
    const host = buildGeneratedModel(doc("insert3"))
    expect(anchorNames(host)).toEqual({
      bays: ["Slot 1", "Slot 2", "Slot 3"],
      empties: ["Slot 1", "Slot 2", "Slot 3"],
    })
    const insert = buildGeneratedModel(doc("lc6"))
    const bays = ["Slot 1", "Slot 2", "Slot 3"].map((name, i) => ({
      name,
      position: String(i + 1),
      installed: i === 1,
      part: null,
    }))
    const { root, drawn } = assembleModel(
      host,
      [{ bay: "Slot 2", position: "2", scene: insert }],
      bays,
      "filler"
    )
    expect([...drawn]).toEqual(["Slot 2"])
    root.updateMatrixWorld(true)
    const named = namedNodes(root)
    expect(named.get("empty:Slot 2")!.visible).toBe(false)
    expect(named.get("empty:Slot 1")!.visible).toBe(true)
    // `{module}` resolved to the bay's position; the ports inside slot 2.
    const ports = new Map<string, THREE.Object3D>()
    root.traverse((o) => {
      const a = parseAnchor(o.userData.gltfName)
      if (a?.kind === "port") ports.set(a.name, o)
    })
    expect(ports.has("2/1")).toBe(true)
    expect(ports.has("2/R")).toBe(true)
    const slot = doc("insert3").bays["Slot 2"]
    const half = slot.slot[0] / 2000
    for (let i = 1; i <= 6; i++) {
      const x = v(ports.get(`2/${i}`)!, [0, 0, 0]).x
      expect(Math.abs(x - slot.m[3])).toBeLessThan(half)
    }
    // The front ports end where the slot's frame does.
    const z = v(ports.get("2/1")!, [0, 0, 0]).z
    expect(z).toBeGreaterThanOrEqual(doc("insert3").box[0][2] - 1e-9)
  })
})
