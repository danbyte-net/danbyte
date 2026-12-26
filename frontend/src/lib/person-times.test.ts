import { describe, expect, it } from "vitest"

import type { DateTimeSettings } from "@/lib/api"
import { changesText, lastSeenText } from "@/lib/person-times"

const S: DateTimeSettings = {
  date_format: "DD.MM.YYYY",
  time_style: "24h",
  timezone: "Europe/Copenhagen",
}
// Tuesday 2 June 2026, 14:00 in Copenhagen.
const NOW = new Date("2026-06-02T12:00:00Z")
const change = (open: boolean, changes_at: string | null) =>
  changesText({ open, changes_at, tz: "Europe/Copenhagen" }, S, NOW)

describe("changesText", () => {
  it("says it on the reader's clock and calendar", () => {
    expect(change(true, "2026-06-02T14:00:00Z")).toBe("until 16:00")
    expect(change(false, "2026-06-02T13:00:00Z")).toBe("Back at 15:00")
    expect(change(false, "2026-06-03T06:00:00Z")).toBe("Back tomorrow at 08:00")
    // 23:00 UTC is already Wednesday here.
    expect(change(false, "2026-06-02T23:00:00Z")).toBe("Back tomorrow at 01:00")
    expect(change(false, "2026-06-08T06:00:00Z")).toBe("Back Monday at 08:00")
    expect(change(false, "2026-06-09T06:00:00Z")).toBe(
      "Back 09.06.2026 at 08:00"
    )
    expect(change(true, "2026-06-03T04:00:00Z")).toBe("until tomorrow at 06:00")
  })
  it("says whose time it is when the clocks differ", () => {
    const at = { open: false, changes_at: "2026-06-02T13:00:00Z" }
    expect(changesText({ ...at, tz: "America/New_York" }, S, NOW)).toBe(
      "Back at 15:00, your time"
    )
    // Another zone, the same clock.
    expect(changesText({ ...at, tz: "Europe/Oslo" }, S, NOW)).toBe(
      "Back at 15:00"
    )
  })
  it("has nothing to say about always and unknown", () => {
    expect(change(true, null)).toBe("")
    expect(changesText({ open: null, changes_at: null, tz: "" }, S, NOW)).toBe(
      ""
    )
  })
})

describe("lastSeenText", () => {
  it("goes from now to the date", () => {
    const at = (iso: string) => lastSeenText(iso, S, NOW)
    expect(at("2026-06-02T11:59:00Z")).toBe("Now")
    expect(at("2026-06-02T11:55:00Z")).toBe("5 min ago")
    expect(at("2026-06-02T08:30:00Z")).toBe("3 h ago")
    expect(at("2026-06-01T21:59:00Z")).toBe("Yesterday")
    expect(at("2026-06-01T06:00:00Z")).toBe("Yesterday")
    expect(at("2026-05-31T12:00:00Z")).toBe("31.05.2026")
  })
})
