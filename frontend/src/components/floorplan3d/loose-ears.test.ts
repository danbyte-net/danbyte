import * as THREE from "three"
import { describe, expect, it } from "vitest"

import {
  earChoices,
  rackMountDraft,
  rackMountOf,
  rackMountPayload,
} from "@/lib/rack-mount"
import type { RackMountBlock } from "@/lib/rack-mount"

import { fitMatrix, fittedModel, measureModel } from "./device-model"
import { sharedAssembly } from "./rack-model-draw"
import { rackSlotPose, rackSlotTargetM } from "./rack-models"
import type { SceneDevice, SceneRack } from "./world"

const LOOSE: RackMountBlock = {
  ears: true,
  ears_loose: true,
  positions: { front: 0 },
  default: "front",
  rails: "none",
}
const MODEL = { fit: "auto", up: "y", front: "+z" } as const

/** A 294 mm case, 26 mm tall and 30 mm behind the front of its 482.6 mm
 * brackets, which are a unit tall. */
function desktop() {
  const root = new THREE.Group()
  const box = (w: number, h: number, d: number) =>
    new THREE.Mesh(
      new THREE.BoxGeometry(w, h, d),
      new THREE.MeshStandardMaterial()
    )
  const body = box(0.294, 0.026, 0.2)
  body.name = "Case"
  body.position.set(0, 0.022, -0.13)
  const ears = new THREE.Group()
  ears.name = "Rack_Ears_Loose"
  const plates = box(0.4826, 0.044, 0.002)
  plates.position.set(0, 0.022, -0.001)
  ears.add(plates)
  root.add(body, ears)
  return root
}

const device = (choice = "") =>
  ({
    u_height: 1,
    position: 5,
    face: "front",
    rack_width: "full",
    rack_side: "",
    is_full_depth: false,
    rack_mount: rackMountOf(LOOSE, choice),
    width_mm: 294,
    height_mm: 26,
    depth_mm: 200,
  }) as SceneDevice
const rack = {
  u_height: 42,
  starting_unit: 1,
  desc_units: false,
  width: 19,
  devices: [],
} as unknown as SceneRack

describe("loose brackets", () => {
  it("are hidden and left out of a model's size", () => {
    const scene = desktop()
    const { box, earsBox } = measureModel(scene)
    expect(box.getSize(new THREE.Vector3()).x).toBeCloseTo(0.294)
    expect(earsBox!.getSize(new THREE.Vector3()).x).toBeCloseTo(0.4826)
    expect(scene.getObjectByName("Rack_Ears_Loose")!.visible).toBe(false)
  })

  it("show where a rack holds the device by them, at its real size", () => {
    const scene = desktop()
    const { box, earsBox } = measureModel(scene)
    const entry = {
      status: "ready" as const,
      scene,
      triangles: 0,
      box,
      earsBox,
      anchors: { bays: [], empties: [] },
    }
    const names = (ears: boolean) =>
      sharedAssembly({
        entry,
        parts: [],
        bays: null,
        emptyMode: "filler",
        groupKey: String(ears),
        ears,
      }).meshes.length
    expect([names(true), names(false)]).toEqual([2, 1])

    const d = device()
    const fit = fittedModel(box, MODEL, rackSlotTargetM(rack, d))
    expect(fit.scale).toBeCloseTo(1)
    const earsY = earsBox!
      .clone()
      .applyMatrix4(fitMatrix(fit))
      .getCenter(new THREE.Vector3()).y
    const stood = rackSlotPose(rack, d, 1, fit.size, { z: fit.position[2] })
    const hung = rackSlotPose(rack, d, 1, fit.size, {
      z: fit.position[2],
      earsY,
    })
    // The brackets fill the unit, so the case hangs in its middle.
    expect(hung.position[1] - stood.position[1]).toBeCloseTo(
      (0.04445 - 0.026) / 2
    )
    // And its front stands 30 mm behind theirs.
    const front = hung.position[2] - fit.size[2] / 2
    const shelf = device("none")
    const off = rackSlotPose(rack, shelf, 1, fit.size)
    expect(front - (off.position[2] - fit.size[2] / 2)).toBeCloseTo(0.028)
  })

  it("can be left off, and are kept by the form", () => {
    expect(earChoices(LOOSE)).toEqual(["front", "none"])
    expect(earChoices({ ...LOOSE, ears_loose: false })).toEqual(["front"])
    expect(rackMountOf(LOOSE, "none").ears).toBe(false)
    expect(rackMountPayload(rackMountDraft(LOOSE))).toEqual(LOOSE)
  })
})
