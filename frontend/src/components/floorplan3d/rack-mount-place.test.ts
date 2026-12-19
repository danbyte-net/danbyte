import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { EAR_PLATE_MM, rackMountOf } from "@/lib/rack-mount"
import type { RackMountBlock, RackMountInfo } from "@/lib/rack-mount"

import { fittedModel } from "./device-model"
import type { ModelEntry } from "./device-model"
import { anchorMatrices } from "./port-plugs"
import {
  instancedParts,
  placeInstances,
  sharedAssembly,
  slotMatrix,
} from "./rack-model-draw"
import type { RackModelDraw } from "./rack-model-draw"
import {
  LEGACY_LOOK,
  postSegmentMatrices,
  postSpotsAt,
  railPlanesM,
} from "./rack-kit-math"
import type { SceneLook } from "./rack-kit-math"
import { rackSlotPose, rackSlotTargetM } from "./rack-models"
import { deviceBoxM, portLocalM, rackRailPlanesM } from "./world"
import type { SceneDevice, SceneModel, SceneRack } from "./world"

/**
 * Racked gear on its rails (lib/rack-mount, world `rackRailPlanesM`): the
 * box and the model stand on the rack's rail plane, out by the ears'
 * offset, turned round on the rear rail; the instanced model and every
 * anchor its overlays take from the shared copy follow the shifted slot.
 */

const BLOCK: RackMountBlock = {
  ears: true,
  positions: { front: 0, mid: 220, rear: 430 },
  default: "front",
  rails: "none",
}

const rack = (look?: Partial<SceneLook>): SceneRack =>
  ({
    id: "r",
    name: "R1",
    u_height: 42,
    starting_unit: 1,
    desc_units: false,
    width: 19,
    outer_width_mm: 600,
    outer_depth_mm: 1000,
    devices: [],
    ...(look ? { look: { ...LEGACY_LOOK, ...look } } : {}),
  }) satisfies SceneRack

const MODEL: SceneModel = {
  url: "/sw.glb",
  source: "type",
  fit: "auto",
  up: "y",
  front: "-z",
}

const dev = (
  mount: RackMountInfo | undefined,
  over: Partial<SceneDevice> = {}
): SceneDevice =>
  ({
    id: "d",
    name: "sw1",
    position: 10,
    face: "front",
    rack_side: "",
    u_height: 1,
    rack_width: "full",
    is_full_depth: false,
    rack_mount: mount,
    model: MODEL,
    ...over,
  }) as SceneDevice

/** The box's front plane (the faceplate) and the model's (its fitted
 * box's most forward point), z in the rack frame. */
const boxFront = (r: SceneRack, d: SceneDevice) => {
  const b = deviceBoxM(r, d, 0.6, 1)
  return b.mountedRear ? b.dz + b.dd / 2 : b.dz - b.dd / 2
}
const SIZE = [0.4826, 0.044, 0.4] as const
const modelFront = (r: SceneRack, d: SceneDevice) => {
  const p = rackSlotPose(r, d, 1, SIZE)
  return d.face === "rear"
    ? p.position[2] + SIZE[2] / 2
    : p.position[2] - SIZE[2] / 2
}

describe("rail planes", () => {
  it("keeps the legacy cabinet's rails without a Look", () => {
    expect(rackRailPlanesM(1, undefined)).toEqual({ front: -0.45, rear: 0.45 })
    expect(railPlanesM(1, LEGACY_LOOK)).toEqual(rackRailPlanesM(1, null))
  })
})

/** Eared gear stands out by its ears' plate, whose back is on the rail. */
const P = EAR_PLATE_MM / 1000

describe("ear position", () => {
  it("leaves front-fitted and unrecorded gear where it stood", () => {
    for (const m of [undefined, rackMountOf(null), rackMountOf(BLOCK)]) {
      expect(boxFront(rack(), dev(m))).toBeCloseTo(-0.45 - P, 9)
      expect(modelFront(rack(), dev(m))).toBeCloseTo(-0.45 - P, 9)
    }
  })

  it("moves the faceplate out by each position's offset", () => {
    const mid = dev(rackMountOf(BLOCK, "mid"))
    const rear = dev(rackMountOf(BLOCK, "rear"))
    expect(boxFront(rack(), mid)).toBeCloseTo(-0.45 - 0.22 - P, 9)
    expect(modelFront(rack(), mid)).toBeCloseTo(-0.45 - 0.22 - P, 9)
    expect(boxFront(rack(), rear)).toBeCloseTo(-0.45 - 0.43 - P, 9)
    expect(modelFront(rack(), rear)).toBeCloseTo(-0.45 - 0.43 - P, 9)
  })

  it("stands a recessed fitting's model on its ears, the box on its faceplate", () => {
    const recessed = { ...BLOCK, positions: { front: -40, rear: 300 } }
    // Front: the ears on the rail, the faceplate 40 mm behind them.
    const f = dev(rackMountOf(recessed))
    expect(modelFront(rack(), f)).toBeCloseTo(-0.45 - P, 9)
    expect(boxFront(rack(), f)).toBeCloseTo(-0.41 - P, 9)
    // Rear fitting: the faceplate 300 mm out, the model's ears 40 mm more.
    const r = dev(rackMountOf(recessed, "rear"))
    expect(boxFront(rack(), r)).toBeCloseTo(-0.75 - P, 9)
    expect(modelFront(rack(), r)).toBeCloseTo(-0.79 - P, 9)
  })

  it("puts an earless device's faceplate on the front rail", () => {
    const earless = rackMountOf({
      ears: false,
      positions: {},
      default: "",
      rails: "sliding",
    })
    expect(boxFront(rack(), dev(earless))).toBeCloseTo(-0.45, 9)
    expect(modelFront(rack(), dev(earless))).toBeCloseTo(-0.45, 9)
  })

  it("shifts rear-mounted gear toward the rear, on the rear rail", () => {
    const d = dev(rackMountOf(BLOCK, "mid"), { face: "rear" })
    expect(boxFront(rack(), d)).toBeCloseTo(0.45 + 0.22 + P, 9)
    expect(modelFront(rack(), d)).toBeCloseTo(0.45 + 0.22 + P, 9)
    expect(rackSlotPose(rack(), d, 1, SIZE).rotY).toBeCloseTo(Math.PI, 9)
    // The rear rail of a rail depth: 740 mm behind the front one.
    const r = rack({ frame: "4-post", rail_depth_mm: 740 })
    expect(boxFront(r, d)).toBeCloseTo(-0.45 + 0.74 + 0.22 + P, 9)
  })

  it("mounts 2-post gear on the one mid-depth rail", () => {
    const r = rack({ frame: "2-post" })
    const front = dev(rackMountOf(BLOCK, "mid"))
    expect(boxFront(r, front)).toBeCloseTo(-0.22 - P, 9)
    expect(modelFront(r, front)).toBeCloseTo(-0.22 - P, 9)
    const back = dev(rackMountOf(BLOCK), { face: "rear" })
    expect(boxFront(r, back)).toBeCloseTo(P, 9)
    expect(modelFront(r, back)).toBeCloseTo(P, 9)
  })

  it("moves the box's port markers with it", () => {
    const flush = deviceBoxM(rack(), dev(undefined), 0.6, 1)
    const mid = deviceBoxM(rack(), dev(rackMountOf(BLOCK, "mid")), 0.6, 1)
    const at = { x: 0.3, y: 0.5 }
    const a = portLocalM(flush, at)
    const b = portLocalM(mid, at)
    expect(b[2] - a[2]).toBeCloseTo(-0.22, 9)
    expect(b[0]).toBeCloseTo(a[0], 9)
    expect(b[1]).toBeCloseTo(a[1], 9)
  })
})

// ── the instanced path ──────────────────────────────────────────────────────

function switchScene(): THREE.Group {
  const root = new THREE.Group()
  const body = new THREE.Mesh(
    new THREE.BoxGeometry(0.44, 0.044, 0.4),
    new THREE.MeshStandardMaterial({ color: "#2a2a2a" })
  )
  body.userData.gltfName = "body"
  root.add(body)
  const port = new THREE.Object3D()
  port.userData.gltfName = "port:Gi1/0/1"
  port.position.set(-0.1, 0.02, -0.2)
  root.add(port)
  root.updateMatrixWorld(true)
  return root
}

describe("instanced models on the rails", () => {
  const scene = switchScene()
  const entry: ModelEntry = {
    status: "ready",
    scene,
    triangles: 0,
    box: new THREE.Box3().setFromObject(scene),
    anchors: { bays: [], empties: [] },
  }
  const r = rack()
  const mounts = [
    rackMountOf(BLOCK),
    rackMountOf(BLOCK, "mid"),
    rackMountOf(BLOCK, "rear"),
  ]
  const draws: RackModelDraw[] = mounts.map((m, i) => {
    const d = dev(m, { id: `d${i}`, position: 1 + i })
    const fit = fittedModel(entry.box!, MODEL, rackSlotTargetM(r, d))
    return {
      level: "full",
      entry,
      parts: [],
      fit,
      pose: rackSlotPose(r, d, 1, fit.size),
      bays: null,
      emptyMode: "filler",
      groupKey: "/sw.glb|full|mount",
    }
  })
  const ids = draws.map((_, i) => `d${i}`)
  const shared = sharedAssembly(draws[0])
  const parts = instancedParts(shared.meshes, draws.length, true)
  placeInstances(parts, null, draws, ids, {})

  it("draws each instance out by its own ear offset", () => {
    const body = parts.find((p) => p.part.mesh.userData.gltfName === "body")!
    const z = draws.map((_, i) => {
      const m = new THREE.Matrix4()
      body.im.getMatrixAt(i, m)
      return new THREE.Vector3().setFromMatrixPosition(m).z
    })
    expect(z[1] - z[0]).toBeCloseTo(-0.22, 5)
    expect(z[2] - z[0]).toBeCloseTo(-0.43, 5)
  })

  it("puts each member's anchors where its shifted slot puts the port", () => {
    const [anchor] = anchorMatrices(shared.root, [
      { port: "Gi1/0/1", bay: null },
    ])
    const at = draws.map((d) =>
      new THREE.Vector3().setFromMatrixPosition(
        new THREE.Matrix4().multiplyMatrices(
          slotMatrix(d.pose, d.fit),
          new THREE.Matrix4().multiplyMatrices(shared.root.matrix, anchor!)
        )
      )
    )
    // The port sits 0.2 m behind the model's front (its box's −Z face).
    expect(at[0].z).toBeCloseTo(-0.45 - P, 5)
    expect(at[1].z).toBeCloseTo(-0.67 - P, 5)
    expect(at[2].z).toBeCloseTo(-0.88 - P, 5)
  })
})

// ── by the model's origin, in a kit's open frame ────────────────────────────

/** An open 4-post kit's fit (the Generic OPEN-4POST): its front rail
 * 100 mm behind the front, its posts 40 mm deep behind their rail face. */
const OPEN_FIT = {
  u1_mm: 130,
  rail_inset_mm: 100,
  cap_mm: 48,
  ref_u: 42,
  post_outer_mm: 260,
  post_depth_mm: 40,
}
const openRack = (): SceneRack =>
  rack({
    frame: "4-post",
    rail_depth_mm: 740,
    front_door: "none",
    rear_door: "none",
    side_panels: false,
    kit: {
      id: "k",
      name: "OPEN-4POST",
      frame: "4-post",
      parts: {},
      colours: {},
      fit: OPEN_FIT,
      widths_mm: [600],
      depths_mm: [1000],
      model_url: "/kit.glb",
      far_url: null,
    },
  })

/** The kit's front post's rail face (z, rack frame): its `post:segment`
 * repeated on the front rail, as rack-kit draws it. */
function postFace(r: SceneRack): number {
  const rails = railPlanesM(1, r.look)
  // A left post as modelled, in the rack frame: its rail face at min z.
  const seg = new THREE.Box3(
    new THREE.Vector3(-0.26, 0.13, 0.1),
    new THREE.Vector3(-0.225, 0.13 + 0.04445, 0.14)
  )
  const [m] = postSegmentMatrices(seg, postSpotsAt("4-post", -0.26, rails), 1)
  return seg.clone().applyMatrix4(m).min.z
}

/** A model as a pack ships it (spec §3): metres, front on +Z, its origin
 * the front of its ears. `ahead` stands in front of the ears (jacks,
 * handles, a bezel); `earless` drops the ears, the origin its faceplate. */
function packModel(opts: {
  depth: number
  ahead: number
  earless?: boolean
  units?: number
}): THREE.Group {
  const h = 0.04445 * (opts.units ?? 1)
  const root = new THREE.Group()
  const add = (w: number, hh: number, d: number, x: number, z: number) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, hh, d))
    m.position.set(x, hh / 2, z)
    root.add(m)
  }
  add(0.44, h, opts.depth, 0, -opts.depth / 2)
  if (!opts.earless)
    for (const s of [-1, 1]) add(0.0213, h, 0.002, s * 0.23065, -0.001)
  if (opts.ahead > 0) add(0.4, h * 0.6, opts.ahead, 0, opts.ahead / 2)
  root.updateMatrixWorld(true)
  return root
}

const PACK: SceneModel = { ...MODEL, front: "+z" }

/** Where an authored point of a placed model lands in the rack (z). */
function placedZ(
  r: SceneRack,
  d: SceneDevice,
  scene: THREE.Object3D,
  p: [number, number, number],
  model: SceneModel = PACK,
  byOrigin = true
): number {
  const box = new THREE.Box3().setFromObject(scene)
  const fit = fittedModel(box, model, rackSlotTargetM(r, d))
  const origin = { z: fit.position[2], generated: !!model.generated }
  const pose = rackSlotPose(r, d, 1, fit.size, byOrigin ? origin : null)
  return new THREE.Vector3(...p).applyMatrix4(slotMatrix(pose, fit)).z
}

describe("racked models stand by their origin", () => {
  const r = openRack()
  const face = postFace(r)

  it("draws the kit's rail face on the rack's rail plane", () => {
    expect(face).toBeCloseTo(-0.4, 9)
    expect(railPlanesM(1, r.look).front).toBeCloseTo(-0.4, 9)
  })

  it("puts an eared switch's ears on the rail's face, its ports in front", () => {
    // Ports 2.2 mm out of the ears (the GEN-SW switches).
    const sw = packModel({ depth: 0.4, ahead: 0.0022 })
    const d = dev(rackMountOf(BLOCK))
    expect(placedZ(r, d, sw, [0.231, 0.02, 0])).toBeCloseTo(face - P, 6)
    expect(placedZ(r, d, sw, [0.231, 0.02, -0.002])).toBeCloseTo(face, 6)
    expect(placedZ(r, d, sw, [0, 0.02, 0.0022])).toBeCloseTo(
      face - P - 0.0022,
      6
    )
  })

  it("keeps a patch panel's ears on the rail however far its jacks stand out", () => {
    // Copper jacks flush; LC/SC adapters 4.5 mm out; ST bulkheads 13.5 mm.
    for (const ahead of [0, 0.0045, 0.0135]) {
      const panel = packModel({ depth: 0.15, ahead })
      const d = dev(rackMountOf(BLOCK))
      expect(placedZ(r, d, panel, [0.231, 0.02, 0])).toBeCloseTo(face - P, 6)
      expect(placedZ(r, d, panel, [0, 0.02, ahead])).toBeCloseTo(
        face - P - ahead,
        6
      )
      // Stood by its box, the jacks pushed the ears behind the rail face.
      expect(placedZ(r, d, panel, [0.231, 0.02, 0], PACK, false)).toBeCloseTo(
        face - P + ahead,
        6
      )
    }
  })

  it("stands an earless rail-mounted server's faceplate on the rail, its bezel in front", () => {
    const earless = rackMountOf({
      ears: false,
      positions: {},
      default: "",
      rails: "sliding",
    })
    // A 2U server with a 25 mm bezel ahead of its faceplate.
    const server = packModel({
      depth: 0.7,
      ahead: 0.025,
      earless: true,
      units: 2,
    })
    const d = dev(earless, { u_height: 2, is_full_depth: true })
    expect(placedZ(r, d, server, [0, 0.04, 0])).toBeCloseTo(face, 6)
    expect(placedZ(r, d, server, [0, 0.04, 0.025])).toBeCloseTo(face - 0.025, 6)
  })

  it("moves the origin out by the fitting's shift", () => {
    const sw = packModel({ depth: 0.4, ahead: 0.003 })
    const d = dev(rackMountOf(BLOCK, "mid"))
    expect(placedZ(r, d, sw, [0.231, 0.02, 0])).toBeCloseTo(face - 0.22 - P, 6)
  })

  it("turns rear-mounted gear round on the rear rail by its origin", () => {
    const sw = packModel({ depth: 0.3, ahead: 0.005 })
    const d = dev(rackMountOf(BLOCK), { face: "rear" })
    const rearRail = railPlanesM(1, r.look).rear
    expect(placedZ(r, d, sw, [0.231, 0.02, 0])).toBeCloseTo(rearRail + P, 6)
    expect(placedZ(r, d, sw, [0, 0.02, 0.005])).toBeCloseTo(
      rearRail + P + 0.005,
      6
    )
  })

  it("stands a generated model's faceplate on the rail, its ears' plate in front", () => {
    // Generated (#544): metres, front on −Z, the faceplate at z 0, the
    // ears' plate drawn in front of it and ports 4 mm out.
    const gen = new THREE.Group()
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.44, 0.0437, 0.1))
    body.position.set(0, 0.0437 / 2, 0.05)
    const ears = new THREE.Mesh(new THREE.BoxGeometry(0.4826, 0.0437, 0.002))
    ears.position.set(0, 0.0437 / 2, -0.001)
    const ports = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.02, 0.004))
    ports.position.set(0, 0.02, -0.002)
    gen.add(body, ears, ports)
    gen.updateMatrixWorld(true)
    const model: SceneModel = {
      ...MODEL,
      fit: "native",
      front: "-z",
      generated: true,
    }
    const d = dev(rackMountOf(null))
    expect(placedZ(r, d, gen, [0, 0.02, 0], model)).toBeCloseTo(face, 6)
    expect(placedZ(r, d, gen, [0.24, 0.02, -0.002], model)).toBeCloseTo(
      face - P,
      6
    )
  })

  it("places a model whose origin is outside its box by the box", () => {
    // Its origin a metre in front of it: not made to the spec.
    const odd = packModel({ depth: 0.2, ahead: 0 })
    odd.children.forEach((c) => (c.position.z -= 1))
    odd.updateMatrixWorld(true)
    const d = dev(rackMountOf(BLOCK))
    expect(placedZ(r, d, odd, [0.231, 0.02, -1])).toBeCloseTo(face - P, 6)
  })

  it("keeps a reversed device's rear face on the ear plane", () => {
    const C9300 = { ...BLOCK, positions: { front: 0, reversed: 0 } }
    const sw = packModel({ depth: 0.4, ahead: 0.002 })
    const d = dev(rackMountOf(C9300, "reversed"))
    // Turned round: its back (z −0.4 as authored) toward the front.
    expect(placedZ(r, d, sw, [0, 0.02, -0.4])).toBeCloseTo(face - P, 6)
  })
})

// ── earless shelf gear at its real size ─────────────────────────────────────

describe("earless gear with a recorded size", () => {
  const r = openRack()
  const EARLESS = rackMountOf({
    ears: false,
    positions: {},
    default: "",
    rails: "none",
  })
  /** A desktop box as a pack ships it (mm, front on +Z, origin on its
   * faceplate): the C8231-G2's 310.6 × 28.9 × 205.7 mm. */
  const desktop = (w: number, h: number, d: number) => {
    const root = new THREE.Group()
    const body = new THREE.Mesh(new THREE.BoxGeometry(w, h, d))
    body.position.set(0, h / 2, -d / 2)
    root.add(body)
    root.updateMatrixWorld(true)
    return root
  }
  const placed = (d: SceneDevice, scene: THREE.Object3D) => {
    const box = new THREE.Box3().setFromObject(scene)
    const fit = fittedModel(box, PACK, rackSlotTargetM(r, d))
    const pose = rackSlotPose(r, d, 1, fit.size, { z: fit.position[2] })
    return { fit, pose, m: slotMatrix(pose, fit) }
  }

  it("draws it at its recorded size, never grown to the slot", () => {
    const d = dev(EARLESS, {
      width_mm: 310.6,
      height_mm: 28.9,
      depth_mm: 205.7,
    })
    const { fit, pose, m } = placed(d, desktop(310.6, 28.9, 205.7))
    expect(fit.size[0]).toBeCloseTo(0.3106, 6)
    expect(fit.size[1]).toBeCloseTo(0.0289, 6)
    expect(fit.size[2]).toBeCloseTo(0.2057, 6)
    // Centred across, on its lowest unit, its faceplate on the rail face.
    expect(pose.position[0]).toBe(0)
    expect(pose.position[1]).toBeCloseTo(deviceBoxM(r, d, 0.6, 1).y, 9)
    const faceplate = new THREE.Vector3(0, 10, 0).applyMatrix4(m)
    expect(faceplate.z).toBeCloseTo(postFace(r), 6)
  })

  it("takes the width alone and keeps the slot's height as a cap", () => {
    // FPR1010: 199.4 mm wide, 46.4 mm tall in 2U, no height recorded.
    const d = dev(EARLESS, { u_height: 2, width_mm: 199.4, depth_mm: 205 })
    const { fit } = placed(d, desktop(199.4, 46.4, 205))
    expect(fit.scale).toBeCloseTo(0.001, 9)
    expect(fit.size[0]).toBeCloseTo(0.1994, 6)
  })

  it("leaves eared gear fitted to the rack face, shrinking a wider model", () => {
    // An HPE 1U server's model is 492 mm across its ears.
    const d = dev(rackMountOf(BLOCK), { width_mm: 434.6, height_mm: 42.8 })
    const slot = rackSlotTargetM(r, dev(undefined))
    expect(slot.w).toBeCloseTo(0.4826, 9)
    expect(slot.h).toBeCloseTo(0.04445, 9)
    expect(rackSlotTargetM(r, d)).toEqual(slot)
    const { fit } = placed(d, desktop(492, 44, 700))
    expect(fit.scale * 1000).toBeCloseTo(482.6 / 492, 6)
  })

  it("fills the slot as before without a recorded size", () => {
    expect(rackSlotTargetM(r, dev(EARLESS))).toEqual(
      rackSlotTargetM(r, dev(undefined))
    )
  })

  it("never draws it wider than the opening or taller than its units", () => {
    const d = dev(EARLESS, { width_mm: 470, height_mm: 60 })
    const t = rackSlotTargetM(r, d)
    expect(t.w).toBeCloseTo(0.45, 6)
    expect(t.h).toBeCloseTo(0.04445, 6)
  })

  it("sizes the box without a model the same way", () => {
    const d = dev(EARLESS, {
      width_mm: 310.6,
      height_mm: 28.9,
      depth_mm: 205.7,
    })
    const b = deviceBoxM(r, d, 0.6, 1)
    expect(b.dw).toBeCloseTo(0.3106, 6)
    expect(b.boxH).toBeCloseTo(0.0289, 6)
    expect(b.h).toBeCloseTo(0.0289, 6)
    expect(b.dd).toBeCloseTo(0.2057, 6)
    expect(b.dz - b.dd / 2).toBeCloseTo(postFace(r), 6)
    // Eared gear keeps the opening's width.
    const eared = deviceBoxM(
      r,
      dev(rackMountOf(BLOCK), { width_mm: 300 }),
      0.6,
      1
    )
    expect(eared.dw).toBeCloseTo(0.45 * 0.98, 6)
  })
})
