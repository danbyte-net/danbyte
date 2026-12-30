// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { FloorPlanTile } from "@/lib/api"

import { AimFields } from "./camera-fields"

vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)
afterEach(cleanup)

const joint = (name: string, min: number, max: number) => ({
  name,
  min,
  max,
  rest: 0,
  endless: false,
  a: [0, 1, 0],
  p: [0, 0, 0],
})
const tile = (p: Partial<FloorPlanTile>) =>
  ({
    aim_pan: null,
    aim_tilt: null,
    aim_roll: null,
    fov_deg: null,
    fov_ptz: false,
    linked: {
      camera: {
        joints: [
          joint("pan", -180, 180),
          joint("tilt", 0, 60),
          joint("roll", -95, 95),
        ],
        lenses: [{ name: "1", h: 90, v: 60 }],
      },
    },
    ...p,
  }) as unknown as FloorPlanTile
const type = (name: string, value: string) =>
  fireEvent.change(screen.getByRole("spinbutton", { name }), {
    target: { value },
  })

it("aims only what was moved with the lens's view", () => {
  const onChange = vi.fn()
  render(<AimFields tile={tile({})} onChange={onChange} />)
  type("Tilt", "20")
  expect(onChange).toHaveBeenCalledWith({ aim_tilt: 20 })
})

it("shows where a view set by hand turns the camera, and takes over", () => {
  const onChange = vi.fn()
  render(
    <AimFields
      tile={tile({ fov_deg: 60, aim_pan: 5 })}
      handAim={{ aim_pan: 40, aim_tilt: 30, aim_roll: null }}
      onChange={onChange}
    />
  )
  expect(
    screen.getByRole<HTMLInputElement>("spinbutton", { name: "Turn" }).value
  ).toBe("40")
  type("Rotate", "10")
  expect(onChange).toHaveBeenLastCalledWith({ aim_roll: 10 })
  type("Tilt", "20")
  expect(onChange).toHaveBeenLastCalledWith({
    aim_pan: 40,
    aim_tilt: 20,
    aim_roll: null,
    fov_deg: null,
    fov_direction: null,
    fov_anchor: "",
    fov_ptz: false,
  })
})
