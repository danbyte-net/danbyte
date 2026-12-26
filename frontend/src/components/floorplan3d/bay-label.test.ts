import { afterAll, beforeAll, describe, expect, it } from "vitest"
import * as THREE from "three"

import { bayLabelText, plannedParts } from "@/lib/model-assembly"

import {
  INK_DARK,
  INK_LIGHT,
  disposeSerials,
  findLabelField,
  fitLabel,
  inkOn,
  isBayLabel,
  labelLookCount,
  uprightTurn,
  upInModel,
} from "./bay-label"
import { parseModel } from "./device-model"
import { assembleModel } from "./model-assembly"

const pad4 = (n: number) => (n + 3) & ~3

/**
 * A drive carrier as a pack ships it: the module root, a face quad on
 * z = 0 (facing +Z) in `rgb`, and the `label:bay` empty a hair proud of
 * it with its printable size in the extras. `turn` stands the field on
 * end (the frame turns with a vertical carrier: text bottom to top).
 */
function carrierGlb({
  rgb = [0.05, 0.05, 0.05],
  extras = { danbyte_w: 0.013, danbyte_h: 0.006 },
  turn = false,
  name = "label:bay",
}: {
  name?: string
  rgb?: number[]
  extras?: Record<string, unknown>
  turn?: boolean
} = {}): ArrayBuffer {
  const pos = new Float32Array([
    -0.05, -0.01, 0, 0.05, -0.01, 0, 0.05, 0.01, 0, -0.05, 0.01, 0,
  ])
  const idx = new Uint16Array([0, 1, 2, 0, 2, 3])
  const views = [
    { byteOffset: 0, byteLength: pos.byteLength },
    { byteOffset: pad4(pos.byteLength), byteLength: idx.byteLength },
  ]
  const bin = new Uint8Array(pad4(views[1].byteOffset + idx.byteLength))
  bin.set(new Uint8Array(pos.buffer), 0)
  bin.set(new Uint8Array(idx.buffer), views[1].byteOffset)
  const s = Math.SQRT1_2
  const json = {
    asset: { version: "2.0" },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [
      { name: "DELL-DRIVE-25-SAS-ME5", children: [1, 2] },
      { name: "face", mesh: 0 },
      {
        name,
        translation: [0.01, 0.002, 0.0002],
        // About +Z: +X (the baseline) points up the carrier.
        ...(turn ? { rotation: [0, 0, s, s] } : {}),
        extras,
      },
    ],
    meshes: [{ primitives: [{ attributes: { POSITION: 0 }, indices: 1 }] }],
    materials: [
      {
        name: "Carrier",
        pbrMetallicRoughness: { baseColorFactor: [...rgb, 1] },
      },
    ],
    accessors: [
      {
        bufferView: 0,
        componentType: 5126,
        count: 4,
        type: "VEC3",
        min: [-0.05, -0.01, 0],
        max: [0.05, 0.01, 0],
      },
      { bufferView: 1, componentType: 5123, count: 6, type: "SCALAR" },
    ],
    bufferViews: views.map((v) => ({ buffer: 0, ...v })),
    buffers: [{ byteLength: bin.byteLength }],
  }
  ;(json.meshes[0].primitives[0] as Record<string, unknown>).material = 0
  const jsonBytes = new TextEncoder().encode(JSON.stringify(json))
  const jsonLen = pad4(jsonBytes.byteLength)
  const total = 12 + 8 + jsonLen + 8 + bin.byteLength
  const out = new ArrayBuffer(total)
  const dv = new DataView(out)
  const u8 = new Uint8Array(out)
  dv.setUint32(0, 0x46546c67, true)
  dv.setUint32(4, 2, true)
  dv.setUint32(8, total, true)
  dv.setUint32(12, jsonLen, true)
  dv.setUint32(16, 0x4e4f534a, true)
  u8.fill(0x20, 20, 20 + jsonLen)
  u8.set(jsonBytes, 20)
  dv.setUint32(20 + jsonLen, bin.byteLength, true)
  dv.setUint32(24 + jsonLen, 0x004e4942, true)
  u8.set(bin, 28 + jsonLen)
  return out
}

/** A chassis with `n` bays side by side; `upright` false lays them on
 * their side, as a 2.5in carrier stands in a 2U shelf. */
function chassis(n: number, quarter = false) {
  const root = new THREE.Group()
  for (let i = 0; i < n; i++) {
    const bay = new THREE.Group()
    bay.userData.gltfName = `bay:Drive ${i}`
    bay.position.set(i * 0.02, 0, 0)
    if (quarter) bay.rotation.z = Math.PI / 2
    root.add(bay)
  }
  return root
}

/** Node has no 2D canvas: a stand-in that measures 0.6 em a character. */
const drawn: string[] = []
function fakeCanvas() {
  const ctx = {
    font: "",
    fillStyle: "",
    textAlign: "",
    textBaseline: "",
    measureText: (t: string) => ({ width: t.length * 38.4 }),
    fillText(t: string) {
      drawn.push(`${this.fillStyle}|${t}`)
    },
    drawImage: () => {},
    getImageData: () => ({ data: [0, 0, 0, 255] }),
  }
  return { width: 300, height: 150, getContext: () => ctx }
}

const hadDocument = "document" in globalThis
const hadSelf = "self" in globalThis

beforeAll(() => {
  if (!hadDocument)
    (globalThis as { document?: unknown }).document = {
      createElement: () => fakeCanvas(),
    }
  if (!hadSelf) (globalThis as { self?: unknown }).self = globalThis
})

afterAll(() => {
  if (!hadDocument) delete (globalThis as { document?: unknown }).document
  if (!hadSelf) delete (globalThis as { self?: unknown }).self
})

const labelsIn = (o: THREE.Object3D) => {
  const out: THREE.Mesh[] = []
  o.traverse((c) => {
    if (c instanceof THREE.Mesh && isBayLabel(c)) out.push(c)
  })
  return out
}

describe("reading the field", () => {
  it("finds the empty and its printable size in the extras", async () => {
    const scene = await parseModel(carrierGlb())
    const field = findLabelField(scene)
    expect(field).not.toBeNull()
    expect(field!.w).toBeCloseTo(0.013)
    expect(field!.h).toBeCloseTo(0.006)
    expect(field!.node.children).toHaveLength(0)
  })

  it("prints nothing in a field without a usable size", async () => {
    for (const extras of [
      {},
      { danbyte_w: 0.013 },
      { danbyte_w: -0.013, danbyte_h: 0.006 },
      { danbyte_w: "13", danbyte_h: 0.006 },
      { danbyte_w: 13, danbyte_h: 6 },
    ]) {
      const scene = await parseModel(carrierGlb({ extras }))
      expect(findLabelField(scene)).toBeNull()
    }
  })
})

describe("the text", () => {
  it("is the bay's label, else its position, else its name", () => {
    expect(bayLabelText({ name: "Drive 3", position: "3", label: "03" })).toBe(
      "03"
    )
    expect(bayLabelText({ name: "Drive 3", position: "3", label: " " })).toBe(
      "3"
    )
    expect(bayLabelText({ name: "Drive 3", position: "" })).toBe("Drive 3")
  })

  it("rides with each planned part", () => {
    const part = { url: "/m.glb", far_url: null }
    const planned = plannedParts(
      [
        { name: "Drive 0", label: "00", position: "0", installed: true, part },
        { name: "Drive 1", position: "1", installed: true, part },
      ],
      new Set(["Drive 0", "Drive 1"])
    )
    expect(planned.map((p) => p.label)).toEqual(["00", "1"])
  })
})

describe("standing it upright", () => {
  const X = new THREE.Vector3(1, 0, 0)
  const Y = new THREE.Vector3(0, 1, 0)
  const Z = new THREE.Vector3(0, 0, 1)
  const up = new THREE.Vector3(0, 1, 0)
  const neg = (v: THREE.Vector3) => v.clone().negate()

  it("keeps a field that reads as authored", () => {
    expect(uprightTurn(X, Y, up)).toBe(0)
    // Tilted under 45°: still as authored.
    const t = new THREE.Vector3(0.3, 1, 0).normalize()
    expect(uprightTurn(new THREE.Vector3(1, -0.3, 0).normalize(), t, up)).toBe(
      0
    )
  })

  it("turns text that would read upside down or bottom to top", () => {
    expect(uprightTurn(neg(X), neg(Y), up)).toBe(2)
    // Baseline up the carrier: text bottom to top, turned clockwise.
    expect(uprightTurn(Y, neg(X), up)).toBe(3)
    // Top to bottom: turned the other way.
    expect(uprightTurn(neg(Y), X, up)).toBe(1)
  })

  it("leaves a face looking up or down as authored", () => {
    expect(uprightTurn(X, neg(Z), up)).toBe(0)
    expect(uprightTurn(neg(X), Z, up)).toBe(0)
  })

  it("reads up from the fit's turn", () => {
    // A model authored Z-up is tipped -90° about X to stand.
    const e = new THREE.Euler(-Math.PI / 2, 0, 0, "YXZ")
    const u = upInModel(e)
    expect(u.x).toBeCloseTo(0)
    expect(u.y).toBeCloseTo(0)
    expect(u.z).toBeCloseTo(1)
  })
})

describe("sizing", () => {
  it("fills the field's height when the text is short", () => {
    const s = fitLabel(0.013, 0.006, 1, 0)
    expect(s.h).toBeCloseTo(0.006)
    expect(s.w).toBeCloseTo(0.006)
  })

  it("shrinks long text to the field's width", () => {
    const s = fitLabel(0.013, 0.006, 5, 0)
    expect(s.w).toBeCloseTo(0.013)
    expect(s.h).toBeCloseTo(0.0026)
  })

  it("runs a quarter-turned text along the field's height", () => {
    const s = fitLabel(0.013, 0.006, 2, 3)
    expect(s.w).toBeCloseTo(0.006)
    expect(s.h).toBeCloseTo(0.003)
  })
})

describe("ink", () => {
  it("is light on a dark face and dark on a light one", () => {
    expect(inkOn(new THREE.Color("#18181b"))).toBe(INK_LIGHT)
    expect(inkOn(new THREE.Color("#d4d4d8"))).toBe(INK_DARK)
  })
})

describe("serial numbers", () => {
  const glb = () =>
    carrierGlb({
      name: "label:serial",
      rgb: [0.8, 0.8, 0.8],
      extras: { danbyte_w: 0.04, danbyte_h: 0.004 },
    })

  it("prints the device's own and each module's, not each other's", async () => {
    const scene = await parseModel(glb())
    const root0 = scene.clone(true)
    const bay = new THREE.Group()
    bay.userData.gltfName = "bay:FAN 1"
    root0.add(bay)
    const parts = [{ bay: "FAN 1", position: "1", serial: "FAN42", scene }]
    const up = new THREE.Vector3(0, 1, 0)
    const both = assembleModel(root0, parts, null, "filler", up, "FOC1234")
    const texts = labelsIn(both.root).map((l) => l.userData.danbyteLabel)
    expect(texts.sort()).toEqual(["FAN42", "FOC1234"])
    expect(drawn).toContain(`${INK_DARK}|FAN42`)
    // Only the module has one: the chassis' sticker stays empty.
    const one = labelsIn(assembleModel(root0, parts, null).root)
    expect(one.map((l) => l.userData.danbyteLabel)).toEqual(["FAN42"])
  })

  it("starts at the field's left edge and keeps no look behind", async () => {
    const scene = await parseModel(glb())
    const before = labelLookCount()
    const up = new THREE.Vector3(0, 1, 0)
    const { root } = assembleModel(scene, [], null, "filler", up, "AB1")
    const [label] = labelsIn(root)
    expect(label.position.x - label.scale.x / 2).toBeCloseTo(0.01 - 0.02, 6)
    expect(label.scale.y).toBeCloseTo(0.004)
    expect(labelLookCount()).toBe(before)
    let gone = 0
    const mat = label.material as THREE.MeshStandardMaterial
    mat.addEventListener("dispose", () => gone++)
    mat.map!.addEventListener("dispose", () => gone++)
    disposeSerials(root)
    expect(gone).toBe(2)
  })

  it("prints nothing without a number", async () => {
    const scene = await parseModel(glb())
    for (const s of [null, "", "  "])
      expect(
        labelsIn(assembleModel(scene, [], null, "filler", undefined, s).root)
      ).toHaveLength(0)
  })
})

describe("printing in the assembly", () => {
  it("prints each bay's text in its module's field, one look per text", async () => {
    const carrier = await parseModel(carrierGlb())
    const before = labelLookCount()
    const parts = ["0", "1", "1"].map((label, i) => ({
      bay: `Drive ${i}`,
      position: String(i),
      label,
      scene: carrier,
    }))
    const { root } = assembleModel(chassis(3), parts, null)
    const labels = labelsIn(root)
    expect(labels.map((l) => l.userData.danbyteLabel)).toEqual(["0", "1", "1"])
    // Two texts, two shared materials; one plane geometry for all.
    expect(labelLookCount() - before).toBe(2)
    expect(labels[1].material).toBe(labels[2].material)
    expect(labels[0].material).not.toBe(labels[1].material)
    expect(new Set(labels.map((l) => l.geometry)).size).toBe(1)
    const mat = labels[0].material as THREE.MeshStandardMaterial
    expect(mat.map).toBeInstanceOf(THREE.CanvasTexture)
    expect(labels[0].castShadow).toBe(false)
    // Light ink on the dark carrier.
    expect(drawn).toContain(`${INK_LIGHT}|0`)
    // At the field's centre, a hair proud of it, sized to it.
    root.updateMatrixWorld(true)
    const p = new THREE.Vector3().setFromMatrixPosition(labels[1].matrixWorld)
    expect(p.x).toBeCloseTo(0.02 + 0.01, 6)
    expect(p.y).toBeCloseTo(0.002, 6)
    expect(p.z).toBeGreaterThan(0.0002)
    expect(labels[0].scale.y).toBeLessThanOrEqual(0.006 + 1e-9)
    expect(labels[0].scale.x).toBeLessThanOrEqual(0.013 + 1e-9)
  })

  it("prints nothing without a text or a field", async () => {
    const carrier = await parseModel(carrierGlb())
    const bare = new THREE.Group()
    const { root } = assembleModel(
      chassis(2),
      [
        { bay: "Drive 0", position: "0", scene: carrier },
        { bay: "Drive 1", position: "1", label: "1", scene: bare },
      ],
      null
    )
    expect(labelsIn(root)).toHaveLength(0)
  })

  it("turns a vertical carrier's text upright", async () => {
    // The field turned with the carrier: baseline up, text bottom to top.
    const carrier = await parseModel(carrierGlb({ turn: true }))
    const { root } = assembleModel(
      chassis(1),
      [{ bay: "Drive 0", position: "0", label: "7", scene: carrier }],
      null
    )
    const [label] = labelsIn(root)
    root.updateMatrixWorld(true)
    const e = label.matrixWorld.elements
    const textUp = new THREE.Vector3(e[4], e[5], e[6]).normalize()
    expect(textUp.y).toBeCloseTo(1, 5)
  })

  it("turns the text of a carrier the bay lays on its side", async () => {
    const carrier = await parseModel(carrierGlb())
    const { root } = assembleModel(
      chassis(1, true),
      [{ bay: "Drive 0", position: "0", label: "7", scene: carrier }],
      null
    )
    const [label] = labelsIn(root)
    root.updateMatrixWorld(true)
    const e = label.matrixWorld.elements
    expect(new THREE.Vector3(e[4], e[5], e[6]).normalize().y).toBeCloseTo(1, 5)
  })

  it("stands upright in the frame it is told is up", async () => {
    const carrier = await parseModel(carrierGlb())
    const { root } = assembleModel(
      chassis(1),
      [{ bay: "Drive 0", position: "0", label: "7", scene: carrier }],
      null,
      "filler",
      new THREE.Vector3(0, -1, 0)
    )
    const [label] = labelsIn(root)
    root.updateMatrixWorld(true)
    const e = label.matrixWorld.elements
    expect(new THREE.Vector3(e[4], e[5], e[6]).normalize().y).toBeCloseTo(-1, 5)
  })
})
