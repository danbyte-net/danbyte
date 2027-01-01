import { expect, it } from "vitest"

import { trayAt } from "./world"
import type { SceneTray } from "./world"

const plan = { ceiling_mm: 3000, cell_mm: 600 }
const tray = (id: string, y: number, elevation_mm: number) =>
  ({
    id,
    elevation_mm,
    level: "overhead",
    width_mm: 300,
    points: [
      [0, y],
      [10, y],
    ],
  }) as unknown as SceneTray
const trays = [
  tray("low", 2, 2000),
  tray("high", 2, 2600),
  tray("side", 3, 2000),
]
const at = (x: number, y: number, z: number) =>
  trayAt(plan, trays, undefined, [x, y, z])

it("finds the tray a pressed cable lies in", () => {
  expect(at(3, 2.05, 1.25)).toBe("low")
  expect(at(3, 2.65, 1.25)).toBe("high")
  expect(at(3, 2.05, 1.75)).toBe("side")
  // A cable on its way down to a rack, and one beside the tray.
  expect(at(3, 1.5, 1.2)).toBeNull()
  expect(at(3, 2.05, 1.5)).toBeNull()
})
