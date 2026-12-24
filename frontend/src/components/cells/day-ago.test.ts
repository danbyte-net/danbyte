import { describe, expect, it } from "vitest"

import { dayAgo } from "./day-ago"

describe("how long ago a day is", () => {
  it("counts days, never hours", () => {
    expect(dayAgo("2026-12-24", "2026-12-24")).toBe("today")
    expect(dayAgo("2026-12-23", "2026-12-24")).toBe("yesterday")
    expect(dayAgo("2026-11-18", "2026-12-24")).toBe("36 days ago")
    // The host's clock is ahead of ours.
    expect(dayAgo("2026-12-25", "2026-12-24")).toBe("today")
  })
})
