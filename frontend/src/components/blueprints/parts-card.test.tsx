// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { BlueprintRackCheck, BlueprintParts } from "@/lib/api"
import {
  ChecksCard,
  PartsCard,
  checksByRack,
  partRows,
  partsCsv,
  warningLines,
} from "./parts-card"

// The parts list and the rack checks of a blueprint review.

const { copyMock, downloadMock } = vi.hoisted(() => ({
  copyMock: vi.fn<(v: string, done?: string) => Promise<boolean>>(),
  downloadMock: vi.fn(),
}))
vi.mock("@/lib/clipboard", () => ({ copyWithToast: copyMock }))
vi.mock("@/lib/table-export", async (orig) => ({
  ...(await orig<object>()),
  downloadBlob: downloadMock,
}))

const parts: BlueprintParts = {
  devices: [
    { manufacturer: "Cisco", model: "C9300", count: 3, u_each: 1, u_total: 3 },
  ],
  racks: [
    { manufacturer: "", type: "", u_height: 24, count: 2 },
    { manufacturer: "APC", type: "AR3100", u_height: 42, count: 1 },
  ],
  cables: [{ type: "CAT6", length: "2", length_unit: "m", count: 2 }],
}

const check = (over: Partial<BlueprintRackCheck>): BlueprintRackCheck => ({
  rack: { id: "r1", name: "R1" },
  kind: "power",
  level: "warning",
  text: "Power 7.2 kW of 6.0 kW",
  used: 7200,
  limit: 6000,
  ...over,
})

afterEach(() => {
  cleanup()
  copyMock.mockReset()
  downloadMock.mockReset()
})

describe("parts list", () => {
  it("lists devices, racks and cables in one table", () => {
    const rows = partRows(parts)
    expect(rows.map((r) => [r.kind, r.part, r.size, r.count, r.units])).toEqual(
      [
        ["Device", "C9300", "1 U", 3, 3],
        ["Rack", "", "24 U", 2, null],
        ["Rack", "AR3100", "42 U", 1, null],
        ["Cable", "CAT6", "2 m", 2, null],
      ]
    )
    expect(partRows(null)).toEqual([])
  })

  it("writes CSV with a header and quoted cells", () => {
    const csv = partsCsv(partRows(parts)).split("\r\n")
    expect(csv[0]).toBe('"Kind","Manufacturer","Part","Size","Count","Total U"')
    expect(csv[1]).toBe('"Device","Cisco","C9300","1 U","3","3"')
    expect(csv[4]).toBe('"Cable","","CAT6","2 m","2",""')
  })

  it("copies and downloads the CSV", () => {
    copyMock.mockResolvedValue(true)
    render(<PartsCard parts={parts} filename="branch-parts" />)
    expect(screen.getByText("Cisco C9300")).toBeTruthy()
    expect(screen.getByText("APC AR3100")).toBeTruthy()
    expect(screen.getByText("No type")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Copy CSV" }))
    expect(copyMock.mock.calls[0][0]).toContain('"Device","Cisco","C9300"')
    fireEvent.click(screen.getByRole("button", { name: "Download CSV" }))
    expect(downloadMock.mock.calls[0][0]).toBe("branch-parts.csv")
    expect(downloadMock.mock.calls[0][2]).toContain('"Rack","APC","AR3100"')
  })

  it("says when there is nothing to buy", () => {
    render(
      <PartsCard parts={{ devices: [], racks: [], cables: [] }} filename="x" />
    )
    expect(screen.getByText("No parts.")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Copy CSV" })).toBeNull()
  })
})

describe("rack checks", () => {
  const checks = [
    check({}),
    check({ kind: "weight", level: "info", text: "No max weight" }),
    check({
      rack: { id: null, name: "RA" },
      kind: "space",
      text: "Full: 2 of 2 U used",
    }),
    check({
      rack: { id: null, name: "a rack you can't see" },
      kind: null,
      level: "info",
      text: "No figures",
    }),
  ]

  it("groups by rack and names only the warnings", () => {
    expect(checksByRack(checks).map(([name, l]) => [name, l.length])).toEqual([
      ["R1", 2],
      ["RA", 1],
      ["a rack you can't see", 1],
    ])
    expect(warningLines(checks)).toEqual([
      "R1: Power 7.2 kW of 6.0 kW",
      "RA: Full: 2 of 2 U used",
    ])
  })

  it("shows one row per rack with a badge per check", () => {
    render(<ChecksCard checks={checks} />)
    expect(screen.getByText("2 warnings")).toBeTruthy()
    expect(screen.getByText("Power 7.2 kW of 6.0 kW")).toBeTruthy()
    expect(screen.getByText("No figures")).toBeTruthy()
    expect(screen.getByText("Weight").getAttribute("data-variant")).toBe("info")
    expect(screen.getByText("Power").getAttribute("data-variant")).toBe(
      "warning"
    )
  })

  it("shows nothing without checks", () => {
    const { container } = render(<ChecksCard checks={[]} />)
    expect(container.innerHTML).toBe("")
  })
})
