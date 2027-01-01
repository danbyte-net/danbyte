import { describe, expect, it } from "vitest"

import {
  deviceUpsDraft,
  deviceUpsPayload,
  minutesText,
  moduleUpsDraft,
  moduleUpsPayload,
  upsSummary,
} from "@/lib/ups"
import type { DeviceTypeUps } from "@/lib/api"

const UPS: DeviceTypeUps = {
  kind: "ups",
  kw: 30,
  phases_in: 3,
  voltage_in: "400 V",
  battery: { wh: 500, chemistry: "vrla" },
  runtime: [
    {
      strings: 1,
      points: [
        [10, 16],
        [20, 6],
      ],
    },
    { strings: 2, points: [[10, 40]] },
  ],
}

describe("a UPS in the forms", () => {
  it("comes back as it was", () => {
    expect(deviceUpsPayload(deviceUpsDraft(UPS))).toEqual(UPS)
    expect(deviceUpsPayload(deviceUpsDraft(null))).toBeNull()
  })

  it("shows the table with a row per load", () => {
    expect(deviceUpsDraft(UPS).runtime).toEqual({
      strings: ["1", "2"],
      rows: [
        { kw: "10", minutes: ["16", "40"] },
        { kw: "20", minutes: ["6", ""] },
      ],
    })
  })

  it("keeps only what its kind has", () => {
    const d = { ...deviceUpsDraft(UPS), kind: "battery" as const }
    expect(deviceUpsPayload(d)).toEqual({
      kind: "battery",
      battery: { wh: 500, chemistry: "vrla" },
    })
    const m = { ...moduleUpsDraft(null), kind: "power" as const, kw: "10" }
    expect(moduleUpsPayload({ ...m, wh: "5" })).toEqual({
      kind: "power",
      kw: 10,
    })
  })
})

describe("the texts", () => {
  it("writes minutes", () => {
    expect([6.54, 42.2, 60, 80].map(minutesText)).toEqual([
      "6.5 min",
      "42 min",
      "1 h",
      "1 h 20 min",
    ])
  })

  it("names the kind", () => {
    expect(upsSummary(UPS)).toBe("UPS, 30 kW, Lead-acid (VRLA), 500 Wh")
    expect(upsSummary({ kind: "battery", battery: { wh: 12000 } })).toBe(
      "Battery cabinet, 12 kWh"
    )
    expect(upsSummary({ kind: "battery", wh: 500, life_years: 5 })).toBe(
      "Battery module, 500 Wh, lasts 5 years"
    )
    expect(upsSummary({ kind: "battery" })).toBe("Battery")
  })
})
