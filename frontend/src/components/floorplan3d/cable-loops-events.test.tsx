// @vitest-environment jsdom
import { act } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as THREE from "three"
import {
  _roots,
  createRoot,
  events,
  extend,
  unmountComponentAtNode,
} from "@react-three/fiber"
import type { ThreeEvent } from "@react-three/fiber"

import { RackLoops } from "./cable-loops-3d"
import type { LoopTube } from "./loop-mesh"
import { PORT_MARKERS_KEY, PortPickPrecedence } from "./port-pick"
import type { SceneRack } from "./world"

// The label is DOM over the canvas: here only which cable it names.
const shown = vi.hoisted(() => ({ label: null as string | null }))
vi.mock("./cable-hover-card", async () => {
  const { useLayoutEffect } = await import("react")
  return {
    CableHoverCard: ({ label }: { label: string }) => {
      useLayoutEffect(() => {
        shown.label = label
        return () => {
          shown.label = null
        }
      }, [label])
      return null
    },
  }
})

extend(THREE as unknown as Parameters<typeof extend>[0])

// r3f's own events, driven by hand: two cords across the view, 60 mm in
// front of a device, and a port on the device behind the upper one.

const canvases: HTMLCanvasElement[] = []

beforeEach(() => vi.useFakeTimers())
afterEach(async () => {
  for (const c of canvases.splice(0))
    await act(async () => unmountComponentAtNode(c))
  vi.useRealTimers()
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

const RACK = {
  id: "r",
  name: "r",
  u_height: 12,
  starting_unit: 1,
  desc_units: false,
  width: 19,
  outer_width_mm: 600,
  outer_depth_mm: 1000,
  devices: [
    {
      id: "d",
      name: "d",
      position: 5,
      face: "front",
      rack_side: "",
      u_height: 2,
      rack_width: "full",
      is_full_depth: false,
      image_ports: null,
    },
  ],
} as unknown as SceneRack

const Y = 0.32
const tube = (id: string, y: number): LoopTube => ({
  cableId: id,
  cord: {
    cable_id: id,
    numid: 1,
    label: id,
    color: "",
    type: "cat6",
    outer_diameter_mm: null,
    ends: [],
  },
  points: [
    [-0.2, y, -0.6],
    [0.2, y, -0.6],
  ],
  color: "#2563eb",
  radius: 0.01,
  jacket: { radius: 0.01, pitch: 0, count: 1 },
  bend: 0.025,
  startUp: null,
  endUp: null,
  apart: [0, 0],
})
const TUBES = [tube("upper", Y), tube("lower", Y - 0.04)]

async function mount(all: number | null = null) {
  const canvas = document.createElement("canvas")
  canvas.getBoundingClientRect = () =>
    ({ left: 0, top: 0, width: 400, height: 400 }) as DOMRect
  canvases.push(canvas)
  const root = createRoot(canvas)
  await root.configure({
    gl: fakeGl(canvas),
    events,
    frameloop: "never",
    size: { width: 400, height: 400, top: 0, left: 0 },
    camera: { position: [0, Y, -1.6], fov: 30 },
  })
  const seen = { port: false, clicked: [] as string[] }
  const port = new THREE.InstancedMesh(
    new THREE.PlaneGeometry(1, 1),
    new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }),
    1
  )
  port.setMatrixAt(
    0,
    new THREE.Matrix4()
      .makeRotationY(Math.PI)
      .setPosition(0, Y, -0.54)
      .multiply(new THREE.Matrix4().makeScale(0.03, 0.03, 1))
  )
  port.computeBoundingSphere()
  await act(async () => {
    root.render(
      <>
        <PortPickPrecedence />
        <RackLoops
          rack={RACK}
          tubes={TUBES}
          all={all}
          lit={null}
          portsFirst={false}
          followed={null}
          selectedDevice={null}
          onPick={(id) => seen.clicked.push(id)}
        />
        <primitive
          object={port}
          userData={{ [PORT_MARKERS_KEY]: true }}
          onPointerMove={(e: ThreeEvent<PointerEvent>) => {
            e.stopPropagation()
            seen.port = true
          }}
          onPointerOut={() => (seen.port = false)}
          onClick={(e: ThreeEvent<MouseEvent>) => {
            e.stopPropagation()
            seen.clicked.push("port")
          }}
        />
      </>
    )
  })
  const s = _roots.get(canvas)!.store.getState()
  s.camera.lookAt(0, Y, 0)
  s.camera.updateMatrixWorld()
  s.scene.updateMatrixWorld(true)
  const h = s.events.handlers!
  const at = (x: number, y: number, buttons = 0) =>
    ({
      offsetX: x,
      offsetY: y,
      clientX: x,
      clientY: y,
      pointerId: 1,
      button: 0,
      buttons,
    }) as unknown as PointerEvent
  const press = (x: number, y: number) => h.onPointerDown(at(x, y, 1))
  return {
    seen,
    move: (x: number, y: number, buttons = 0) =>
      act(async () => {
        h.onPointerMove(at(x, y, buttons))
        canvas.dispatchEvent(
          new MouseEvent("pointermove", { clientX: x, clientY: y, buttons })
        )
      }),
    rest: () => act(async () => vi.advanceTimersByTime(400)),
    drag: (from: [number, number], to: [number, number]) =>
      act(async () => {
        press(...from)
        h.onPointerMove(at(...to, 1))
        h.onPointerUp(at(...to))
        h.onClick(at(...to))
      }),
    click: (x: number, y: number) =>
      act(async () => {
        press(x, y)
        h.onPointerUp(at(x, y))
        h.onClick(at(x, y))
      }),
  }
}

const UPPER: [number, number] = [200, 200]
/** On the upper cord, beside the port. */
const BESIDE: [number, number] = [240, 200]

describe("the pointer on a hanging cable", () => {
  it("stays on it when the device behind it fades it", async () => {
    const v = await mount()
    await v.move(...UPPER)
    expect(shown.label).toBe("upper")
    await v.rest()
    await v.move(...UPPER)
    expect([shown.label, v.seen.port]).toEqual(["upper", false])
    await v.click(...UPPER)
    expect(v.seen.clicked).toEqual(["upper"])
  })

  it("leaves the port to the pointer when the cable was faded before", async () => {
    const v = await mount(0.12)
    await v.move(...BESIDE)
    expect(shown.label).toBe("upper")
    await v.move(...UPPER)
    expect([shown.label, v.seen.port]).toEqual([null, true])
    await v.click(...UPPER)
    expect(v.seen.clicked).toEqual(["port"])
  })

  it("picks nothing while the camera turns", async () => {
    const v = await mount()
    await v.drag([150, 200], [250, 200])
    expect([shown.label, v.seen.clicked]).toEqual([null, []])
  })
})
