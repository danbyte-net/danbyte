import { describe, expect, it } from "vitest"

import type { CableManagerRow } from "@/lib/api"

import { managerPlace } from "./cable-manager-columns"

const row = (over: Partial<CableManagerRow>): CableManagerRow => ({
  id: "1",
  key: "manual:1",
  name: "CM",
  rack: null,
  rack_type: null,
  site: null,
  kind: "horizontal",
  subkind: "",
  side: "",
  face: "front",
  u_from: 3,
  u_to: 3,
  accessory_type: null,
  cables: null,
  full_pct: null,
  ...over,
})

describe("managerPlace", () => {
  it("says the units of a horizontal one and the side of a vertical one", () => {
    expect(managerPlace(row({}))).toBe("U3 · Front")
    expect(managerPlace(row({ u_to: 4, face: "rear" }))).toBe("U3-U4 · Rear")
    expect(
      managerPlace(row({ kind: "vertical", side: "left", u_to: 42 }))
    ).toBe("Left · Front")
  })
})
