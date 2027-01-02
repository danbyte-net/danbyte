// @vitest-environment jsdom
import { act } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import * as THREE from "three"
import {
  _roots,
  createRoot,
  events,
  extend,
  unmountComponentAtNode,
} from "@react-three/fiber"

import type { FloorPlanFloor } from "@/lib/api"

import { BuildingLevels, Slab } from "./building"
import { placeLevels } from "./building-math"
import type { LevelMode } from "./building-math"
import type { ScenePayload } from "./world"

// What a click in a building reaches, by r3f's own events: an object on any
// floor, and never another floor through an empty one.

const scenes = vi.hoisted(() => ({}) as Record<string, unknown>)
vi.mock("./use-scene", () => ({
  useScene: (id: string) => ({ data: scenes[id] }),
}))

extend(THREE as unknown as Parameters<typeof extend>[0])

const canvases: HTMLCanvasElement[] = []
afterEach(async () => {
  for (const c of canvases.splice(0))
    await act(async () => unmountComponentAtNode(c))
})

const fakeGl = (canvas: HTMLCanvasElement) =>
  ({
    setPixelRatio() {},
    setSize() {},
    render() {},
    dispose() {},
    domElement: canvas,
    shadowMap: { enabled: false, type: 0 },
    xr: {
      enabled: false,
      isPresenting: false,
      addEventListener() {},
      removeEventListener() {},
      setAnimationLoop() {},
    },
    outputColorSpace: "",
    toneMapping: 0,
    info: {},
    setAnimationLoop() {},
    getPixelRatio: () => 1,
  }) as unknown as THREE.WebGLRenderer

const floor = (id: string, elevation: number): FloorPlanFloor => ({
  id,
  numid: null,
  name: id,
  floor_order: 0,
  location_id: null,
  kind: "plan",
  elevation,
  ceiling_mm: 3000,
  slab_mm: 300,
  grid_width: 40,
  grid_height: 40,
  cell_mm: 1000,
})
const floors = [floor("b1", -3300), floor("g", 0), floor("1", 3300)]

/** A floor of 40 x 40 m with an outer wall round `from`..`to`, and a device
 * at each of `at`. */
const scene = (from: number, to: number, at: [number, number][]) =>
  ({
    plan: {
      grid_width: 40,
      grid_height: 40,
      cell_mm: 1000,
      ceiling_mm: 3000,
      slab_mm: 300,
    },
    walls: [
      {
        id: "w",
        exterior: true,
        openings: [],
        points: [
          [from, from],
          [to, from],
          [to, to],
          [from, to],
          [from, from],
        ],
      },
    ],
    tiles: at.map(([x, y]) => ({
      id: `${x},${y}`,
      x,
      y,
      w: 1,
      h: 1,
      orientation: 0,
      device: {},
    })),
    trays: [],
    raised_floors: [],
  }) as unknown as ScenePayload

/** From straight above, a click at a place on the plan. */
async function mount(mode: LevelMode, ghostWalls = false) {
  // The basement is wider than the ground floor: seen around it.
  scenes.b1 = scene(0, 40, [
    [20, 20],
    [5, 20],
  ])
  scenes["1"] = scene(10, 30, [[15, 15]])
  const canvas = document.createElement("canvas")
  canvas.getBoundingClientRect = () =>
    ({ left: 0, top: 0, width: 400, height: 400 }) as DOMRect
  canvases.push(canvas)
  const root = createRoot(canvas)
  const clicked: string[] = []
  await root.configure({
    gl: fakeGl(canvas),
    events,
    frameloop: "never",
    size: { width: 400, height: 400, top: 0, left: 0 },
    camera: { position: [20, 200, 20.001], fov: 20 },
    onPointerMissed: () => clicked.push("nothing"),
  })
  await act(async () => {
    root.render(
      <>
        <Slab
          scene={scene(10, 30, [])}
          sink
          onClick={() => clicked.push("empty")}
        />
        <mesh
          position={[15, 1, 15]}
          onClick={(e) => {
            e.stopPropagation()
            clicked.push("rack")
          }}
        >
          <boxGeometry args={[1, 2, 1]} />
        </mesh>
        <BuildingLevels
          levels={placeLevels(floors, "g", mode)}
          ghostWalls={ghostWalls}
          onGo={(f, tile) => clicked.push(`${f} ${tile}`)}
          onEmpty={() => clicked.push("empty")}
        />
      </>
    )
  })
  const s = _roots.get(canvas)!.store.getState()
  s.camera.lookAt(20, 0, 20)
  s.camera.updateMatrixWorld()
  s.scene.updateMatrixWorld(true)
  return {
    clicked,
    click: (at: [number, number, number]) =>
      act(async () => {
        const v = new THREE.Vector3(...at).project(s.camera)
        const e = {
          offsetX: (v.x + 1) * 200,
          offsetY: (1 - v.y) * 200,
          pointerId: 1,
          button: 0,
        } as unknown as PointerEvent
        const h = s.events.handlers!
        h.onPointerDown(e)
        h.onPointerUp(e)
        h.onClick(e)
      }),
  }
}

describe("a click in a building", () => {
  it("picks the rack under a ghosted upper floor", async () => {
    const v = await mount("all")
    await v.click([15, 2, 15])
    expect(v.clicked).toEqual(["rack"])
  })

  it("stops at empty floor, over an object of the level below", async () => {
    const v = await mount("all")
    await v.click([20.5, 0, 20.5])
    expect(v.clicked).toEqual(["empty"])
  })

  it("goes to an object of another level", async () => {
    const v = await mount("upto")
    await v.click([5.5, -3, 20.5])
    expect(v.clicked).toEqual(["b1 5,20"])
  })

  it("does not go anywhere from another level's floor or wall", async () => {
    const v = await mount("upto")
    await v.click([5.5, -3.3, 30])
    await v.click([0, -0.3, 30])
    expect(v.clicked).toEqual(["empty", "empty"])
  })
})
