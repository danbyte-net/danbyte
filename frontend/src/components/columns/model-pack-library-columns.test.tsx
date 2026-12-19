// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { flexRender } from "@tanstack/react-table"
import type { CellContext, ColumnDef } from "@tanstack/react-table"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { LibraryDevice, LibraryPack } from "@/lib/api"
import {
  buildLibraryDeviceColumns,
  buildLibraryPackColumns,
  devicePackTarget,
  libraryActionLabel,
} from "./model-pack-library-columns"

// The device library page (Settings → Device library → Browse library):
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
    ...patch,
  }
}

function device(patch: Partial<LibraryDevice> = {}): LibraryDevice {
  return {
    id: "device/Acme/X1",
    kind: "device",
    vendor: "Acme",
    model: "X1",
    part_number: "P-X1",
    family: "F1",
    category: "switch",
    packs: ["access-points"],
    ...patch,
  }
}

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

describe("library device columns", () => {
  it("gets the pack with an update first, then one not installed", () => {
    const packs = new Map([
      ["a", pack({ id: "a", status: "installed" })],
      ["b", pack({ id: "b", status: "not_installed" })],
      ["c", pack({ id: "c", status: "update_available" })],
    ])
    expect(
      devicePackTarget(device({ packs: ["a", "b", "c"] }), packs)?.id
    ).toBe("c")
    expect(devicePackTarget(device({ packs: ["a", "b"] }), packs)?.id).toBe("b")
    expect(devicePackTarget(device({ packs: ["a"] }), packs)).toBeNull()
    expect(devicePackTarget(device({ packs: ["gone"] }), packs)).toBeNull()
  })

  it("names the pack and installs it from the row", () => {
    const onInstall = vi.fn()
    const p = pack()
    const packs = new Map([[p.id, p]])
    const cols = buildLibraryDeviceColumns({
      canInstall: true,
      onInstall,
      packs,
    })
    expect(cols.map((c) => c.id)).toEqual([
      "vendor",
      "model",
      "part_number",
      "category",
      "family",
      "pack",
      "actions",
    ])
    expect(cell(cols, "pack", device()).textContent).toBe("Access points")
    cleanup()
    cell(cols, "actions", device())
    fireEvent.click(screen.getByRole("button", { name: "Get pack" }))
    expect(onInstall).toHaveBeenCalledWith(p)
  })

  it("filters on vendor and category", () => {
    const cols = buildLibraryDeviceColumns({
      canInstall: false,
      onInstall: vi.fn(),
      packs: new Map(),
    })
    const faceted = cols
      .filter((c) => (c.meta as { facet?: unknown } | undefined)?.facet)
      .map((c) => c.id)
    expect(faceted).toEqual(["vendor", "category"])
  })
})
