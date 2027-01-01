// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { RunTray } from "./lane-edit"
import { LaneRun } from "./lane-run"

afterEach(cleanup)

const nobody: ReadonlySet<string> = new Set()
const trays = (n: number) =>
  Array.from({ length: n }, (_, i) => ({
    id: `t${i}`,
    name: `Tray ${i}`,
    points: [
      [i * 20, 0],
      [i * 20 + 20, 30],
    ],
    reversed: false,
  })) as unknown as RunTray[]

const draw = (n: number, current = "t0") => {
  const onPick = vi.fn()
  const shown = render(
    <LaneRun
      trays={trays(n)}
      current={current}
      full={nobody}
      lit={nobody}
      reached={nobody}
      onPick={onPick}
    />
  )
  return { onPick, ...shown }
}
const line = () =>
  document
    .querySelector("[data-run-tray=t3] [data-line]")
    ?.getAttribute("points")
const press = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }))

it("zooms, moves without choosing a tray, and keeps the view", () => {
  const { onPick, unmount } = draw(8)
  const all = line()
  press("Zoom in")
  const near = line()
  expect(near).not.toBe(all)
  const map = screen.getByRole("group", { name: "Trays of this run" })
  map.setPointerCapture = vi.fn()
  const tray = screen.getByRole("button", { name: "Tray 3" })
  fireEvent.pointerDown(tray, { button: 0, clientX: 100, clientY: 50 })
  fireEvent.pointerMove(tray, { clientX: 60, clientY: 50 })
  fireEvent.pointerUp(tray)
  fireEvent.click(tray)
  expect(line()).not.toBe(near)
  expect(onPick).not.toHaveBeenCalled()
  fireEvent.pointerDown(tray, { button: 0, clientX: 100, clientY: 50 })
  fireEvent.pointerUp(tray)
  fireEvent.click(tray)
  expect(onPick).toHaveBeenCalledWith("t3")
  const moved = line()
  unmount()
  draw(8, "t3")
  expect(line()).toBe(moved)
  press("Fit view")
  expect(line()).toBe(all)
})

it("lets the page scroll when all of it is in view", () => {
  draw(8)
  const map = screen.getByRole("group", { name: "Trays of this run" })
  expect(fireEvent.wheel(map, { deltaY: 100 })).toBe(true)
  expect(fireEvent.wheel(map, { deltaY: -100 })).toBe(false)
  press("Fit view")
})

it("has no zoom for a few trays", () => {
  draw(3)
  expect(screen.queryByRole("button", { name: "Zoom in" })).toBeNull()
})
