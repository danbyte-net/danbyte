// @vitest-environment jsdom
import { useState } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { FloorPlan, FloorPlanTile } from "@/lib/api"

import {
  LineUpCard,
  OverlapChip,
  overlappingRow,
  useLineUp,
} from "./line-up-row"
import { rackOverlaps } from "./real-size"

const plan = {
  layout_mode: "grid",
  cell_mm: 600,
  grid_width: 12,
  grid_height: 10,
} as FloorPlan

const rack = (id: string, x: number, mm = 800) =>
  ({
    id,
    x,
    y: 4,
    width: 1,
    height: 2,
    orientation: 0,
    label: "",
    linked: {
      kind: "rack",
      id,
      name: id,
      route: "",
      size_mm: { width_mm: mm, height_mm: null, depth_mm: 1000 },
    },
  }) as unknown as FloorPlanTile

const tiles = [rack("R1", 5, 600), rack("R2", 6), rack("R3", 7)]

afterEach(cleanup)

function Harness({ onApply }: { onApply: (p: unknown) => void }) {
  const [walls] = useState([
    {
      id: "w1",
      label: "North",
      points: [
        [8.3, 0],
        [8.3, 9],
      ] as never,
      openings: [],
    },
  ])
  const { lineUp, open } = useLineUp({
    tiles,
    walls,
    plan,
    enabled: true,
    onApply,
  })
  const overlaps = rackOverlaps(tiles, plan)
  return (
    <>
      <OverlapChip
        overlaps={overlaps}
        tiles={tiles}
        onLineUp={() => open(overlappingRow(overlaps, tiles, plan))}
      />
      {lineUp && <LineUpCard lineUp={lineUp} tiles={tiles} walls={walls} />}
    </>
  )
}

describe("Line up row", () => {
  it("only says it where it can't act", () => {
    render(<OverlapChip overlaps={rackOverlaps(tiles, plan)} tiles={tiles} />)
    expect(screen.getByText("racks overlap", { exact: false })).toBeTruthy()
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("shows what is in the way and applies the row in one go", () => {
    const onApply = vi.fn()
    render(<Harness onApply={onApply} />)
    fireEvent.click(screen.getByRole("button", { name: "Line up row…" }))
    expect(screen.getByText("Wall North")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Right" }))
    expect(screen.queryByText("Wall North")).toBeNull()
    fireEvent.change(screen.getByLabelText("Gap (mm)"), {
      target: { value: "60" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Line up" }))
    expect(onApply).toHaveBeenCalledTimes(1)
    const patches = onApply.mock.calls[0][0] as Map<string, FloorPlanTile>
    expect([...patches].map(([id, p]) => [id, p.x, p.width])).toEqual([
      ["R1", 4.133, 1],
      ["R2", 5.233, 1.333],
      ["R3", 6.667, 1.333],
    ])
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("refuses a gap out of range", () => {
    render(<Harness onApply={vi.fn()} />)
    fireEvent.click(screen.getByRole("button", { name: "Line up row…" }))
    fireEvent.change(screen.getByLabelText("Gap (mm)"), {
      target: { value: "9000" },
    })
    expect(
      screen.getByRole("button", { name: "Line up" }).hasAttribute("disabled")
    ).toBe(true)
  })
})
