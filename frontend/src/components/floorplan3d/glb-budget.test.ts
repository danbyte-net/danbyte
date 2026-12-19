import { describe, expect, it } from "vitest"

import { glbBudgetError, glbJson, gltfBudgetError } from "./glb-budget"
import { parseModel } from "./device-model"

/** A binary glTF of just a JSON chunk, as the #556 report built it. */
function glb(doc: object): ArrayBuffer {
  let js = new TextEncoder().encode(JSON.stringify(doc))
  const pad = (4 - (js.length % 4)) % 4
  if (pad) {
    const p = new Uint8Array(js.length + pad).fill(0x20)
    p.set(js)
    js = p
  }
  const out = new Uint8Array(20 + js.length)
  const v = new DataView(out.buffer)
  v.setUint32(0, 0x46546c67, true)
  v.setUint32(4, 2, true)
  v.setUint32(8, out.length, true)
  v.setUint32(12, js.length, true)
  v.setUint32(16, 0x4e4f534a, true)
  out.set(js, 20)
  return out.buffer
}

/** `accessors` POSITION accessors of `count` VEC3 floats, no buffer view. */
function bomb(accessors = 4, count = 150_000_000) {
  return {
    asset: { version: "2.0" },
    scene: 0,
    scenes: [{ nodes: [0] }],
    nodes: [{ mesh: 0 }],
    meshes: [
      {
        primitives: Array.from({ length: accessors }, (_, i) => ({
          attributes: { POSITION: i },
        })),
      },
    ],
    accessors: Array.from({ length: accessors }, () => ({
      componentType: 5126,
      count,
      type: "VEC3",
      min: [0, 0, 0],
      max: [1, 1, 1],
    })),
  }
}

describe("glb budget (#556)", () => {
  it("refuses the reporter's 836-byte file", () => {
    const buf = glb(bomb())
    expect(buf.byteLength).toBeLessThan(1024)
    expect(glbBudgetError(buf)).toMatch(/empty geometry/)
  })

  it("never lets three parse it", async () => {
    await expect(parseModel(glb(bomb()))).rejects.toThrow(/empty geometry/)
  })

  it("allows a small zero-filled accessor", () => {
    expect(glbBudgetError(glb(bomb(1, 300)))).toBeNull()
  })

  it("refuses shared children, cycles and deep chains", () => {
    const base = { asset: { version: "2.0" } }
    expect(
      gltfBudgetError({
        ...base,
        nodes: [{ children: [2] }, { children: [2] }, {}],
      })
    ).toMatch(/node tree/)
    expect(
      gltfBudgetError({
        ...base,
        nodes: [{ children: [1] }, { children: [0] }],
      })
    ).toMatch(/node tree/)
    const chain = [
      ...Array.from({ length: 400 }, (_, i) => ({ children: [i + 1] })),
      {},
    ]
    expect(gltfBudgetError({ ...base, nodes: chain })).toMatch(/too deep/)
  })

  it("counts GPU instances against the triangle budget", () => {
    const doc = {
      asset: { version: "2.0" },
      bufferViews: [{ buffer: 0, byteLength: 12 }],
      accessors: [
        { bufferView: 0, componentType: 5123, count: 6, type: "SCALAR" },
        { bufferView: 0, componentType: 5126, count: 1, type: "VEC3" },
        { bufferView: 0, componentType: 5126, count: 600_000, type: "VEC3" },
      ],
      meshes: [{ primitives: [{ attributes: { POSITION: 1 }, indices: 0 }] }],
      nodes: [
        {
          mesh: 0,
          extensions: {
            EXT_mesh_gpu_instancing: { attributes: { TRANSLATION: 2 } },
          },
        },
      ],
      scenes: [{ nodes: [0] }],
    }
    expect(gltfBudgetError(doc)).toMatch(/1200000 triangles/)
  })

  it("reads the JSON chunk and ignores what isn't a GLB", () => {
    expect(glbJson(glb({ asset: { version: "2.0" } }))).toEqual({
      asset: { version: "2.0" },
    })
    expect(glbBudgetError(new ArrayBuffer(8))).toBeNull()
  })
})
