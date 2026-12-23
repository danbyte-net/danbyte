import { describe, expect, it } from "vitest"

import { startedFrom } from "./add-host"

const start = { id: "1", ip_address: "192.0.2.10", name: "", site_id: null }

describe("a device for an address", () => {
  it("says what it gets and where the name is from", () => {
    expect(startedFrom({ ...start, name_from: "" })).toBe(
      "Gets 192.0.2.10 as its primary address."
    )
    expect(startedFrom({ ...start, name: "nas", name_from: "dns" })).toBe(
      "Gets 192.0.2.10 as its primary address. The name is from DNS."
    )
  })
})
