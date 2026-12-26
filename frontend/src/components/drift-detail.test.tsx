// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { DriftDescription } from "./drift-detail"

afterEach(cleanup)

describe("a difference on an interface", () => {
  it.each([
    ["mac_address", "MAC address"],
    ["speed", "Speed"],
    ["enabled", "Enabled"],
    ["vlan", "VLAN"],
  ])("names %s as the form does", (field, label) => {
    render(
      <DriftDescription
        item={{
          kind: "interface_mismatch",
          interface_id: "1",
          name: "Gi1/0/1",
          field,
          intended: "a",
          observed: "b",
        }}
      />
    )
    expect(screen.getByText(label)).toBeTruthy()
    expect(screen.queryByText(field)).toBeNull()
  })
})
