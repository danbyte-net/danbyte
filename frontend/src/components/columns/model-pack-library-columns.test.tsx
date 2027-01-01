// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { flexRender } from "@tanstack/react-table"
import type { CellContext, ColumnDef } from "@tanstack/react-table"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { LibraryPack, LibraryType } from "@/lib/api"
import {
  buildLibraryPackColumns,
  buildLibraryTypeColumns,
  canTick,
  devicePackTarget,
  libraryActionLabel,
} from "./model-pack-library-columns"
import type { LibraryTypeColumnOpts } from "./model-pack-library-columns"

// The device library page (DCIM → Device library → Browse library):
// a pack's status reads as a badge (never a dot), its button says what an
// install would do, and a type's "Get pack" installs the pack it ships in.

function pack(patch: Partial<LibraryPack> = {}): LibraryPack {
  return {
    id: "access-points",
    kind: "pack",
    name: "Access points",
    description: "Wireless access points",
    version: "1.6.73",
    license: "CC-BY-4.0",
    author: "Tester",
    requires: [],
    includes: [],
    counts: { device: 12 },
    types: 12,
    size: 4796786,
    installed_version: null,
    status: "not_installed",
    min_danbyte: "",
    refused: "",
    ...patch,
  }
}

function type(patch: Partial<LibraryType> = {}): LibraryType {
  return {
    id: "device/Acme/X1",
    kind: "device",
    vendor: "Acme",
    model: "X1",
    part_number: "P-X1",
    family: "F1",
    category: "switch",
    u_height: 1,
    ports: 48,
    bays: 0,
    has_3d: true,
    packs: ["access-points"],
    community: false,
    file: "",
    added: null,
    ...patch,
  }
}

const community = (patch: Partial<LibraryType> = {}) =>
  type({
    id: "community/device-types/Cisco/C9606R.yaml",
    model: "Catalyst 9606R",
    has_3d: false,
    packs: [],
    community: true,
    file: "device-types/Cisco/C9606R.yaml",
    ...patch,
  })

function cell<T>(cols: ColumnDef<T, unknown>[], id: string, row: T) {
  const col = cols.find((c) => c.id === id)
  if (!col) throw new Error(`no ${id} column`)
  const ctx = { row: { original: row } } as unknown as CellContext<T, unknown>
  return render(<div>{flexRender(col.cell, ctx)}</div>).container
}

afterEach(cleanup)

describe("library pack columns", () => {
  const onInstall = vi.fn()

  it("shows the status as a badge, never a dot", () => {
    const cols = buildLibraryPackColumns({ canInstall: true, onInstall })
    const el = cell(cols, "status", pack({ status: "installed" }))
    expect(screen.getByText("Installed").getAttribute("data-slot")).toBe(
      "badge"
    )
    expect(el.querySelector(".rounded-full")).toBeNull()
    cleanup()
    const upd = cell(
      cols,
      "status",
      pack({ status: "update_available", installed_version: "1.6.70" })
    )
    expect(upd.textContent).toBe("Update available1.6.70")
    cleanup()
    expect(cell(cols, "status", pack()).textContent).toBe("-")
  })

  it("installs or updates, and offers nothing when current", () => {
    expect(libraryActionLabel("not_installed")).toBe("Install")
    expect(libraryActionLabel("update_available")).toBe("Update")
    expect(libraryActionLabel("installed")).toBeNull()
    const cols = buildLibraryPackColumns({ canInstall: true, onInstall })
    const p = pack()
    cell(cols, "actions", p)
    fireEvent.click(screen.getByRole("button", { name: "Install" }))
    expect(onInstall).toHaveBeenCalledWith(p)
    cleanup()
    const el = cell(cols, "actions", pack({ status: "installed" }))
    expect(el.querySelector("button")).toBeNull()
  })

  it("greys out a pack this Danbyte is too old for", () => {
    const cols = buildLibraryPackColumns({ canInstall: true, onInstall })
    onInstall.mockClear()
    cell(
      cols,
      "actions",
      pack({
        min_danbyte: "0.25.0",
        refused: "Needs Danbyte 0.25.0 or newer.",
      })
    )
    const button = screen.getByRole("button", { name: "Install" })
    expect((button as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(button)
    expect(onInstall).not.toHaveBeenCalled()
  })

  it("has no buttons without install rights", () => {
    const cols = buildLibraryPackColumns({ canInstall: false, onInstall })
    expect(cols.map((c) => c.id)).toEqual([
      "name",
      "description",
      "version",
      "types",
      "size",
      "status",
    ])
  })

  it("marks a bundle and the pending install", () => {
    const cols = buildLibraryPackColumns({
      canInstall: true,
      onInstall,
      pendingId: "access-points",
    })
    expect(cell(cols, "name", pack({ kind: "bundle" })).textContent).toContain(
      "Bundle"
    )
    cleanup()
    cell(cols, "actions", pack())
    expect(screen.getByRole("button").textContent).toBe("Starting…")
  })
})

describe("library type columns", () => {
  const p = pack()
  const make = (over: Partial<LibraryTypeColumnOpts> = {}) =>
    buildLibraryTypeColumns({
      canInstall: true,
      onInstall: vi.fn(),
      packs: new Map([[p.id, p]]),
      canAdd: new Set(["device"]),
      onAdd: vi.fn(),
      ...over,
    })

  it("gets the pack with an update first, then one not installed", () => {
    const packs = new Map([
      ["a", pack({ id: "a", status: "installed" })],
      ["b", pack({ id: "b", status: "not_installed" })],
      ["c", pack({ id: "c", status: "update_available" })],
    ])
    expect(devicePackTarget({ packs: ["a", "b", "c"] }, packs)?.id).toBe("c")
    expect(devicePackTarget({ packs: ["a", "b"] }, packs)?.id).toBe("b")
    expect(devicePackTarget({ packs: ["a"] }, packs)).toBeNull()
    expect(devicePackTarget({ packs: ["gone"] }, packs)).toBeNull()
  })

  it("names a 3D type's pack and installs it from the row", () => {
    const onInstall = vi.fn()
    const cols = make({ onInstall })
    expect(cell(cols, "source", type()).textContent).toBe("Access points")
    expect(cell(cols, "model", type()).textContent).toBe("X13D")
    fireEvent.click(cell(cols, "actions", type()).querySelector("button")!)
    expect(onInstall).toHaveBeenCalledWith(p)
  })

  it("says a community type is one, and adds it", () => {
    const onAdd = vi.fn()
    const cols = make({ onAdd })
    const row = community()
    expect(cell(cols, "source", row).textContent).toBe("Community")
    expect(cell(cols, "model", row).textContent).toBe("Catalyst 9606R")
    fireEvent.click(cell(cols, "actions", row).querySelector("button")!)
    expect(onAdd).toHaveBeenCalledWith(row)
  })

  it("can only tick what can be added", () => {
    const can = new Set(["device"])
    expect(canTick(community(), can)).toBe(true)
    expect(canTick(community({ kind: "module" }), can)).toBe(false)
    expect(canTick(community({ added: { id: "1", name: "x" } }), can)).toBe(
      false
    )
    expect(canTick(type(), can)).toBe(false)
  })

  it("shows an added one as such, without a button", () => {
    const el = cell(
      make(),
      "actions",
      community({ added: { id: "1", name: "x" } })
    )
    expect(el.textContent).toBe("Added")
    expect(el.querySelector("button")).toBeNull()
  })

  it("has no ticks or buttons without rights", () => {
    const cols = make({ canInstall: false, canAdd: new Set() })
    expect(cols.some((c) => c.id === "select" || c.id === "actions")).toBe(
      false
    )
  })

  it("puts the 3D model filter first on the rail", () => {
    const faceted = make()
      .filter((c) => (c.meta as { facet?: unknown } | undefined)?.facet)
      .map((c) => c.id)
    expect(faceted).toEqual(["has_3d", "vendor", "kind", "category"])
  })
})
