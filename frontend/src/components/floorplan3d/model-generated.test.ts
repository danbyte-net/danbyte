import { describe, expect, it } from "vitest"
import * as THREE from "three"

import { openingFromExtras } from "@/lib/model-studio"
import { parseAnchor } from "@/lib/model-assembly"

import cases from "./model-generated.cases.json"
import { anchorNames, assembleModel, namedNodes } from "./model-assembly"
import { findLeds } from "./led-binding"
import {
  buildGeneratedModel,
  isGeneratedDoc,
  markShared,
  partMatrix,
} from "./model-generated"
import type { GeneratedModelDoc } from "./model-generated"
import { findPortCovers } from "./port-covers"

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

type V3 = [number, number, number]

// A part's model as GLTFLoader gives it: a box of the part's size behind
// its opening (the server's PARTS box), and a dust cap for an adapter.
function partScene(box: [V3, V3], cap = false): THREE.Group {
  const [lo, hi] = box
  const root = new THREE.Group()
  const body = new THREE.Group()
  body.userData.gltfName = "PORT-body"
  const g = new THREE.BoxGeometry(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])
  g.translate((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2)
  body.add(new THREE.Mesh(g, new THREE.MeshStandardMaterial()))
  root.add(body)
  if (cap) {
    const c = new THREE.Group()
    c.userData.gltfName = "cover:cap"
    const cg = new THREE.BoxGeometry(0.01, 0.006, 0.002)
    cg.translate(0, 0, 0.007)
    c.add(new THREE.Mesh(cg, new THREE.MeshStandardMaterial()))
    root.add(c)
  }
  markShared(root)
  return root
}

const PART_BOXES: Record<string, [V3, V3]> = {
  rj45: [
    [-0.00705, -0.00685, -0.0153],
    [0.00705, 0.00685, 0.0],
  ],
  sfp: [
    [-0.007075, -0.00475, -0.0563],
    [0.007075, 0.00475, 0.0],
  ],
  "lc-duplex": [
    [-0.00695, -0.0058, -0.021],
    [0.00695, 0.0058, 0.00812],
  ],
}

function scenesFor(d: GeneratedModelDoc) {
  return new Map(
    Object.keys(d.parts ?? {}).map((n) => [
      n,
      partScene(PART_BOXES[n], n === "lc-duplex"),
    ])
  )
}

function bakedByPart(root: THREE.Object3D) {
  const out = new Map<string, THREE.Mesh>()
  root.traverse((o) => {
    if (o instanceof THREE.Mesh && o.userData.portPart)
      out.set(o.userData.portPart as string, o)
  })
  return out
}

describe("port parts", () => {
  it("places a copy of the part at every RJ45 and SFP port", () => {
    const d = doc("switch24p")
    expect(Object.keys(d.parts ?? {}).sort()).toEqual(["rj45", "sfp"])
    const root = buildGeneratedModel(d, scenesFor(d))
    const byPart = bakedByPart(root)
    const rj = byPart.get("rj45")!
    const sfp = byPart.get("sfp")!
    // One baked mesh per part mesh: 24 jacks, 4 cages.
    expect(rj.userData.ports).toHaveLength(24)
    expect(sfp.userData.ports).toHaveLength(4)
    const one = new THREE.BoxGeometry(1, 1, 1).getAttribute("position").count
    expect(rj.geometry.getAttribute("position").count).toBe(one * 24)
    const ports = portNodes(root)
    for (const [mesh, depth, seat] of [
      [rj, 0.0153, 0.0018],
      [sfp, 0.0563, 0.0007],
    ] as const) {
      const pos = mesh.geometry.getAttribute("position")
      ;(mesh.userData.ports as string[]).forEach((name, i) => {
        // Each copy at its port: centred on the opening, running back
        // into the body behind the front face (z = 0, facing -Z).
        const box = new THREE.Box3()
        for (let j = 0; j < one; j++)
          box.expandByPoint(
            new THREE.Vector3().fromBufferAttribute(pos, i * one + j)
          )
        const c = new THREE.Vector3(...d.ports[name].c!)
        const mid = box.getCenter(new THREE.Vector3())
        expect(Math.abs(mid.x - c.x)).toBeLessThan(1e-6)
        expect(Math.abs(mid.y - c.y)).toBeLessThan(1e-6)
        expect(box.min.z).toBeCloseTo(0, 6)
        expect(box.max.z).toBeCloseTo(depth, 6)
        // The port: anchor is where the plug seats, behind the face.
        const at = v(ports.get(name)!, [0, 0, 0])
        expect(at.z).toBeCloseTo(seat, 6)
        expect(Math.abs(at.x - c.x)).toBeLessThan(1e-9)
      })
    }
  })

  it("turns the lower row's jacks over and keeps the anchors' frame", () => {
    const d = doc("switch24p")
    const root = buildGeneratedModel(d, scenesFor(d))
    const ports = portNodes(root)
    for (const name of ["Gi1/0/1", "Gi1/0/2"]) {
      const p = d.ports[name]
      const m = partMatrix(p)
      // The part's +Z out of the face, its +Y the port's up.
      const z = new THREE.Vector3(0, 0, 1).transformDirection(m)
      expect(z.distanceTo(new THREE.Vector3(...p.n))).toBeLessThan(1e-9)
      const y = new THREE.Vector3(0, 1, 0).transformDirection(m)
      expect(y.distanceTo(new THREE.Vector3(...p.v!))).toBeLessThan(1e-9)
      const across = new THREE.Vector3(1, 0, 0).transformDirection(
        ports.get(name)!.matrixWorld
      )
      expect(across.distanceTo(new THREE.Vector3(...p.u))).toBeLessThan(1e-9)
    }
    expect(d.ports["Gi1/0/1"].v).toEqual([0, 1, 0])
    expect(d.ports["Gi1/0/2"].v).toEqual([0, -1, 0])
  })

  it("has the box the server worked out, the parts included", () => {
    for (const k of ["switch24p", "lc12p"] as const) {
      const d = doc(k)
      const box = new THREE.Box3().setFromObject(
        buildGeneratedModel(d, scenesFor(d))
      )
      expect(box.min.toArray().map((x) => +x.toFixed(6) + 0)).toEqual(d.box[0])
      expect(box.max.toArray().map((x) => +x.toFixed(6) + 0)).toEqual(d.box[1])
    }
  })

  it("gives each adapter's dust cap its own port cover", () => {
    const d = doc("lc12p")
    const covers = findPortCovers(buildGeneratedModel(d, scenesFor(d)))
    expect(covers.map((c) => c.name).sort()).toEqual(
      Object.keys(d.ports)
        .filter((n) => d.ports[n].part === "lc-duplex")
        .sort()
    )
    for (const c of covers) expect(c.meshes).toHaveLength(1)
  })

  it("closes the openings of a part that didn't load", () => {
    const d = doc("switch24p")
    const root = buildGeneratedModel(d, new Map([["rj45", null]]))
    const byPart = bakedByPart(root)
    expect(byPart.has("rj45")).toBe(false)
    expect(byPart.has("sfp")).toBe(false)
    // Still every anchor.
    expect(portNodes(root).size).toBe(Object.keys(d.ports).length)
  })
})
