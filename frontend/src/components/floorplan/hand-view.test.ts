import { describe, expect, it } from "vitest"

import type { CameraDoc } from "@/lib/api"

import type { ScenePayload, SceneTile } from "../floorplan3d/world"

import { cameraPose } from "./camera-pose"
import { aimedScene } from "./hand-view"
import { lensBearing } from "./lens-view"

/** A dome: pan about the way out of its mounting, then tilt. */
const DOME: CameraDoc = {
  bounds: [0.12, 0.12, 0.08],
  fit: "native",
  joints: [
    { name: "pan", p: [0.5, 0.5, 0], a: [0, 0, -1], axis: "z", min: -180, max: 180, rest: 0, endless: false }, // prettier-ignore
    { name: "tilt", p: [0.5, 0.5, 0], a: [-1, 0, 0], axis: "x", min: 0, max: 85, rest: 0, endless: false }, // prettier-ignore
  ],
  lenses: [
    { name: "1", h: 90, v: 60, h_tele: null, v_tele: null, p: [0.5, 0.5, 0], n: [0, 0, -1], u: [0, 1, 0] }, // prettier-ignore
  ],
}

const tile = (p: Partial<SceneTile>, camera: CameraDoc | null = DOME) =>
  ({
    id: "c",
    x: 9,
    y: 5,
    w: 1,
    h: 1,
    orientation: 0,
    kind: "device",
    has_fov: true,
    rack: null,
    device: { id: "d", u_height: 0, camera },
    fov_deg: 90,
    fov_distance: 10,
    fov_direction: 0,
    ...p,
  }) as unknown as SceneTile

const scene = (t: SceneTile) =>
  ({
    plan: { cell_mm: 600, ceiling_mm: 3000, grid_width: 20, grid_height: 12 },
    tiles: [t],
    walls: [{ id: "w", points: [[0, 5], [20, 5]], thickness_mm: 100, openings: [] }], // prettier-ignore
    trays: [{ id: "t", points: [[0, 5.5], [20, 5.5]], level: "overhead", elevation_mm: 2600 }], // prettier-ignore
  }) as unknown as ScenePayload

/** The way the camera of the one tile looks: plan degrees and below level. */
function looks(t: SceneTile) {
  const s = aimedScene(scene(t))
  const [at] = s.tiles
  const { look } = cameraPose(s, at, {
    camera: at.device!.camera!,
    u_height: 0,
  }).lenses[0]
  const deg = (lensBearing({ look, up: [0, 1, 0] }) * 180) / Math.PI + 90
  return {
    way: Math.round(((deg % 360) + 360) % 360),
    down: Math.round((Math.asin(-look[1]) * 180) / Math.PI),
  }
}

describe("a camera whose view is set by hand", () => {
  it.each([
    ["the ceiling", { mount: "ceiling" }, [0, 45, 180, 300]],
    ["a pole", { mount: "ceiling", mount_drop_mm: 800 }, [0, 90, 200]],
    ["a turned tile", { mount: "ceiling", orientation: 90 }, [0, 90, 270]],
    ["a tray", { mount: "tray", mount_tray: "t" }, [0, 135, 270]],
    [
      "a tray's side",
      { mount: "tray", mount_tray: "t", mount_side: "left" },
      [320, 0, 40],
    ],
    ["a wall", { mount: "wall", mount_height_mm: 2400 }, [120, 180, 240]],
  ] as [string, Partial<SceneTile>, number[]][])(
    "looks there from %s",
    (_, mount, ways) => {
      for (const fov_direction of ways) {
        const at = looks(tile({ ...mount, fov_direction }))
        expect(Math.abs(at.way - fov_direction)).toBeLessThanOrEqual(1)
        expect(at.down).toBeGreaterThan(20)
      }
    }
  )

  it("tilts up as the view reaches further", () => {
    const near = looks(tile({ mount: "ceiling", fov_distance: 3 }))
    const far = looks(tile({ mount: "ceiling", fov_distance: 30 }))
    expect(near.down).toBeGreaterThan(far.down + 30)
  })

  it("goes as far as its joints do", () => {
    const joints = DOME.joints.map((j) =>
      j.name === "pan" ? { ...j, min: -30, max: 30 } : j
    )
    const { way } = looks(
      tile({ mount: "ceiling", fov_direction: 90 }, { ...DOME, joints })
    )
    expect([30, 90, 150]).toContain(way)
  })

  it("is left alone with a lens's view, all round, or no joints", () => {
    for (const t of [
      tile({ mount: "ceiling", fov_deg: null, aim_pan: 7 }),
      tile({ mount: "ceiling", fov_ptz: true }),
      tile({ mount: "ceiling" }, null),
      tile({ mount: "ceiling" }, { ...DOME, joints: [] }),
    ]) {
      const s = scene(t)
      expect(aimedScene(s)).toBe(s)
    }
  })

  it("keeps the tile it made while nothing changed", () => {
    const t = tile({ mount: "ceiling" })
    const first = aimedScene(scene(t)).tiles[0]
    expect(first).not.toBe(t)
    expect(aimedScene(scene(t)).tiles[0]).toBe(first)
  })
})
