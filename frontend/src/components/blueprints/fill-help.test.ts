import { describe, expect, it } from "vitest"

import type { BlueprintParameter } from "@/lib/api"
import { fillHelp } from "./deploy-wizard"

const params = [
  { name: "base", type: "integer" },
  { name: "guest", type: "boolean" },
  { name: "router", type: "object" },
] as BlueprintParameter[]

describe("fillHelp", () => {
  it("fills settings as they are typed", () => {
    expect(
      fillHelp("Network 10.{{ base }}.0.0/16", { base: "5" }, params)
    ).toBe("Network 10.5.0.0/16")
  })
  it("shows … for empty, unknown and picked settings", () => {
    expect(
      fillHelp(
        "{{base}} {{ nope }} {{ router }}",
        { base: "", router: "x" },
        params
      )
    ).toBe("… … …")
  })
  it("says yes or no for a tick", () => {
    expect(fillHelp("Guest {{ guest }}", { guest: true }, params)).toBe(
      "Guest yes"
    )
  })
  it("is empty without help", () => {
    expect(fillHelp(undefined, {}, params)).toBe("")
  })
})
