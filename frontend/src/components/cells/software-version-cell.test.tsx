// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import type { SoftwareTarget } from "@/lib/api"
import { buildDeviceColumns } from "@/components/columns/device-columns"
import { buildVmColumns } from "@/components/columns/vm-columns"
import {
  SoftwareTargetBadge,
  SoftwareVersionText,
  softwareTargetColumn,
  targetOrigin,
} from "./software-version-cell"

// Software target (#395): the running version, which target counts, and the
// hidden-by-default columns on the device and VM lists.

afterEach(cleanup)

const target = (over: Partial<SoftwareTarget> = {}): SoftwareTarget => ({
  version: "17.9.5",
  state: "off",
  platform: { id: "p1", name: "IOS-XE" },
  matches: [],
  ...over,
})

describe("software version text", () => {
  it("shows the version, and nothing without one", () => {
    const { container } = render(<SoftwareVersionText version="" />)
    expect(container.textContent).toBe("")
    render(<SoftwareVersionText version="8.0.3" />)
    expect(screen.getByText("8.0.3")).toBeTruthy()
  })
})

describe("software target", () => {
  it("says what the target is set for", () => {
    expect(targetOrigin(target())).toBe("Set for the platform")
    expect(targetOrigin(target({ matches: ["role"] }))).toBe(
      "Set for this role"
    )
    expect(
      targetOrigin(target({ matches: ["device_type", "role", "site"] }))
    ).toBe("Set for this device type, role and site")
  })

  it("never calls an unknown version on target", () => {
    render(<SoftwareTargetBadge state="unknown" />)
    expect(screen.getByText("Not known")).toBeTruthy()
  })

  it("buckets rows by the server's state", () => {
    const col = softwareTargetColumn<{ t: SoftwareTarget | null }>({
      get: (r) => r.t,
    })
    const facet = (
      col.meta as unknown as {
        facet: { get: (r: { t: SoftwareTarget | null }) => string }
      }
    ).facet
    expect(facet.get({ t: target() })).toBe("off")
    expect(facet.get({ t: null })).toBe("unknown")
  })
})

describe("list columns", () => {
  it("are on the device and VM lists, hidden by default", () => {
    for (const cols of [buildDeviceColumns(), buildVmColumns()]) {
      for (const id of ["software_version", "software_target"]) {
        const col = cols.find((c) => c.id === id)
        expect(col).toBeTruthy()
        expect((col?.meta as { defaultHidden?: boolean }).defaultHidden).toBe(
          true
        )
      }
    }
  })
})
