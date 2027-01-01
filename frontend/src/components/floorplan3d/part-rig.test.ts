import * as THREE from "three"
import { describe, expect, it } from "vitest"

import { assembleModel, bayBoxes } from "./model-assembly"
import {
  CAGE_AXIS,
  LID,
  MID_BAY,
  PLAYED,
  movingModel,
} from "./moving-model.fixture"
import { atRest, keepClips, partOf, rigOf, viewShot } from "./part-rig"
import { portAnchors } from "./port-plugs"
import { shotCamera } from "./view-camera"
import { CLOSED, openPose } from "./view-motion"

const named = (root: THREE.Object3D, name: string) => {
  const out: THREE.Object3D[] = []
  root.traverse((o) => {
    if (o.userData.gltfName === name) out.push(o)
  })
  return out[0]
}
const worlds = (root: THREE.Object3D) => {
  root.updateMatrixWorld(true)
  const out: number[][] = []
  root.traverse((o) => out.push([...o.matrixWorld.elements]))
  return out
}
const place = (o: THREE.Object3D) =>
  o.getWorldPosition(new THREE.Vector3()).toArray()

describe("PartRig", () => {
  it("finds the parts, and what is in them", () => {
    const root = movingModel()
    expect([...rigOf(root).parts.keys()]).toEqual(["Lid", "Mid Bay"])
    expect(partOf(named(root, "bay:Drive 12"))).toBe("Mid Bay")
    expect(partOf(named(root, "bay:Drive 0"))).toBeNull()
  })

  it("turns right-handed about the axis and slides along it", () => {
    const root = movingModel()
    const bay = named(root, "bay:Drive 12")
    const was = place(bay)
    rigOf(root).apply({
      parts: {
        "Mid Bay": { turn: 90, slide: 0, hidden: false, step: 1 },
        Lid: { turn: 0, slide: 250, hidden: false, step: 1 },
      },
      clip: null,
    })
    const [x, y, z] = place(bay)
    // The front of the cage (+Z of the axis) comes up.
    expect(x).toBeCloseTo(was[0])
    expect(y - CAGE_AXIS[1]).toBeCloseTo(was[2] - CAGE_AXIS[2])
    expect(z - CAGE_AXIS[2]).toBeCloseTo(-(was[1] - CAGE_AXIS[1]))
    expect(place(named(root, "part:Lid"))[2]).toBeCloseTo(-0.35 - 0.25)
  })

  it("takes a part in a part along", () => {
    const root = movingModel()
    const cage = named(root, "part:Mid Bay")
    const door = new THREE.Object3D()
    door.userData.gltfName = "part:Door"
    door.position.set(0, 0.02, 0.12)
    const axis = new THREE.Object3D()
    axis.userData.gltfName = "axis"
    door.add(axis)
    cage.add(door)
    const both = {
      "Mid Bay": { turn: 90, slide: 0, hidden: false, step: 1 },
      Door: { turn: 0, slide: 100, hidden: false, step: 2 },
    }
    rigOf(root).apply({ parts: both, clip: null })
    root.updateMatrixWorld(true)
    // Its own way is up in the cage, which now lies on its back.
    const [, y, z] = place(door)
    expect(y).toBeCloseTo(CAGE_AXIS[1] + 0.12)
    expect(z).toBeCloseTo(CAGE_AXIS[2] - 0.12)
  })

  it("says where a point of the closed model is now", () => {
    const root = movingModel()
    const rig = rigOf(root)
    const light = named(root, "led:MID")
    const was = new THREE.Vector3(...place(light))
    rig.apply(openPose(MID_BAY))
    root.updateMatrixWorld(true)
    const now = was.applyMatrix4(rig.now("Mid Bay")!)
    expect(now.distanceTo(new THREE.Vector3(...place(light)))).toBeLessThan(
      1e-9
    )
    expect(rig.isOpen("Mid Bay")).toBe(true)
    expect(rig.isShown("Lid")).toBe(false)
  })

  it("closes to exactly the transforms it was loaded with", () => {
    const root = movingModel()
    const was = worlds(root)
    const rig = rigOf(root)
    rig.apply(openPose(MID_BAY))
    expect(worlds(root)).not.toEqual(was)
    rig.apply(CLOSED)
    expect(worlds(root)).toEqual(was)
    expect(rig.isOpen("Mid Bay")).toBe(false)
  })

  it("keeps a closed part in place when the model was just hung", () => {
    const root = movingModel()
    const rig = rigOf(root)
    const wall = new THREE.Group()
    wall.rotation.x = Math.PI
    wall.position.y = 2
    wall.add(root)
    // Nothing has drawn it there yet.
    rig.apply(CLOSED)
    expect(rig.isOpen("Mid Bay")).toBe(false)
    expect(rig.isOpen("Lid")).toBe(false)
  })

  it("moves with the model turned and scaled in the viewer", () => {
    const root = movingModel()
    const holder = new THREE.Group()
    holder.rotation.y = Math.PI
    holder.scale.setScalar(2)
    holder.add(root)
    holder.updateMatrixWorld(true)
    const rig = rigOf(root)
    rig.apply(openPose(LID))
    expect(
      new THREE.Vector3().setFromMatrixPosition(rig.now("Lid")!).z
    ).toBeCloseTo(-0.25)
  })
})

describe("an animation from Blender", () => {
  const at = (t: number) => ({ parts: {}, clip: { name: "Open", at: t } })

  it("ends where the same movement as turn and slide ends", () => {
    const moved = rigOf(movingModel())
    moved.apply(openPose(MID_BAY))
    const root = movingModel()
    const rig = rigOf(root)
    expect(rig.clipSeconds("Open")).toBeCloseTo(1)
    expect(rig.clipSeconds("Shut")).toBe(0)
    rig.apply(openPose(PLAYED))
    const light = named(root, "led:MID")
    root.updateMatrixWorld(true)
    const now = new THREE.Vector3(...place(light))
    for (const part of ["Mid Bay", "Lid"]) {
      const a = rig.now(part)!.elements
      const b = moved.now(part)!.elements
      a.forEach((v, i) => expect(v).toBeCloseTo(b[i], 5))
    }
    rig.apply(CLOSED)
    root.updateMatrixWorld(true)
    const was = new THREE.Vector3(...place(light))
    expect(now.y).toBeGreaterThan(was.y + 0.05)
  })

  it("starts closed, and closes to exactly where it was", () => {
    const root = movingModel()
    const was = worlds(root)
    const rig = rigOf(root)
    rig.apply(at(0))
    expect(rig.isOpen("Mid Bay")).toBe(false)
    rig.apply(at(0.75))
    rig.apply(at(0.25))
    expect(rig.isOpen("Mid Bay")).toBe(false)
    expect(rig.isOpen("Lid")).toBe(true)
    rig.apply(CLOSED)
    expect(worlds(root)).toEqual(was)
  })

  it("plays on every copy, and never moves a module's node instead", () => {
    const module = new THREE.Group()
    const same = new THREE.Object3D()
    same.name = "part_Mid_Bay"
    module.add(same)
    const { root } = assembleModel(
      movingModel(),
      [{ bay: "Drive 0", position: "0", scene: module }],
      null
    )
    const rig = rigOf(root)
    rig.apply(openPose(PLAYED))
    expect(rig.isOpen("Mid Bay")).toBe(true)
    const inModule = named(root, "bay:Drive 0").children[0].children[0]
    expect(inModule.name).toBe("part_Mid_Bay")
    expect(inModule.quaternion.w).toBe(1)
  })

  it("finds an animated node that has no name", () => {
    const scene = new THREE.Group()
    const part = new THREE.Object3D()
    part.userData.gltfName = "part:X"
    scene.add(part)
    keepClips(scene, [
      new THREE.AnimationClip("Go", 1, [
        new THREE.VectorKeyframeTrack(
          `${part.uuid}.position`,
          [0, 1],
          [0, 0, 0, 0, 1, 0]
        ),
      ]),
    ])
    const rig = rigOf(scene.clone(true))
    rig.apply({ parts: {}, clip: { name: "Go", at: 0.5 } })
    expect(rig.now("X")!.elements[13]).toBeCloseTo(0.5)
  })

  it("frames the view with the animation at its end", () => {
    const { shot } = viewShot(movingModel(), new THREE.Matrix4(), PLAYED)
    const same = viewShot(movingModel(), new THREE.Matrix4(), MID_BAY).shot
    shot.max.forEach((v, i) => expect(v).toBeCloseTo(same.max[i], 5))
  })
})

describe("what is worked out in the closed model", () => {
  it("is the same with a view open", () => {
    const { root, drawn } = assembleModel(
      movingModel(),
      [],
      [
        { name: "Drive 0", position: "0", installed: false, part: null },
        { name: "Drive 12", position: "12", installed: false, part: null },
      ]
    )
    const rig = rigOf(root)
    const closed = JSON.stringify(bayBoxes(root, drawn))
    const port = portAnchors(root, [{ port: "Mid", bay: null }])[0]!
    expect(port.part).toBe("Mid Bay")
    rig.apply(openPose(MID_BAY))
    expect(JSON.stringify(bayBoxes(root, drawn))).toBe(closed)
    expect(
      portAnchors(root, [{ port: "Mid", bay: null }])[0]!.matrix.elements
    ).toEqual(port.matrix.elements)
    expect(bayBoxes(root, drawn).map((b) => [b.bay, b.part])).toEqual([
      ["Drive 0", null],
      ["Drive 12", "Mid Bay"],
    ])
    expect(rig.pose).toEqual(openPose(MID_BAY))
    expect(atRest(root, () => rig.pose)).toBe(CLOSED)
  })

  it("carries a seated module along", () => {
    const module = new THREE.Group()
    module.add(new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.02, 0.1)))
    const { root, drawn } = assembleModel(
      movingModel(),
      [{ bay: "Drive 12", position: "12", scene: module }],
      [{ name: "Drive 12", position: "12", installed: true, part: null }]
    )
    const rig = rigOf(root)
    const box = bayBoxes(root, drawn).find((b) => b.bay === "Drive 12")!
    expect(box.kind).toBe("module")
    rig.apply(openPose(MID_BAY))
    root.updateMatrixWorld(true)
    const seated = named(root, "bay:Drive 12").children[0]
    const now = box.box
      .getCenter(new THREE.Vector3())
      .applyMatrix4(rig.now("Mid Bay")!)
    expect(now.distanceTo(new THREE.Vector3(...place(seated)))).toBeLessThan(
      1e-6
    )
  })
})

describe("viewShot", () => {
  it("looks at the part where it ends, and leaves the model alone", () => {
    const model = movingModel()
    const was = worlds(model)
    const { shot, bounds } = viewShot(model, new THREE.Matrix4(), MID_BAY)
    expect(worlds(model)).toEqual(was)
    expect(shot.camera).toBe("front-high")
    // The cage has come up; the hidden lid is not in the picture.
    expect(shot.max[1]).toBeGreaterThan(0.1)
    expect(bounds.min.z).toBeGreaterThan(-0.71)
  })

  it("takes the camera from the model without a named side", () => {
    const { shot } = viewShot(movingModel(), new THREE.Matrix4(), {
      ...LID,
      id: "eye",
    })
    const { position, target } = shotCamera(shot, 35, 2)
    expect(position).toEqual([0, 0.7, -1.2])
    expect(target[1]).toBeLessThan(0.7)
  })
})

describe("shotCamera", () => {
  const box = { min: [-0.2, 0, -0.1], max: [0.2, 0.1, 0.1] } as const
  const shot = (camera: "front" | "left" | "top") =>
    shotCamera({ min: [...box.min], max: [...box.max], camera }, 35, 1)

  it("stands on the named side, seen from the front", () => {
    expect(shot("front").position[2]).toBeLessThan(-0.5)
    expect(shot("left").position[0]).toBeGreaterThan(0.2)
    expect(shot("top").position[1]).toBeGreaterThan(0.5)
  })

  it("keeps the whole box in the picture", () => {
    const { position, target } = shot("front")
    const cam = new THREE.PerspectiveCamera(35, 1, 0.01, 10)
    cam.position.set(...position)
    cam.lookAt(...target)
    cam.updateMatrixWorld(true)
    for (const x of [box.min[0], box.max[0]])
      for (const y of [box.min[1], box.max[1]])
        for (const z of [box.min[2], box.max[2]]) {
          const p = new THREE.Vector3(x, y, z).project(cam)
          expect(Math.max(Math.abs(p.x), Math.abs(p.y))).toBeLessThan(1)
        }
  })
})
