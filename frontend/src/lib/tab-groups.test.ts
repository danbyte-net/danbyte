import { describe, expect, it } from "vitest"

import { buildBar, headingInto, overflowing } from "./tab-groups"

const TABS = [
  { value: "overview", label: "Overview" },
  { value: "monitoring", label: "Checks", group: "Monitoring" },
  { value: "snmp", label: "SNMP", group: "Monitoring" },
  { value: "certificates", label: "Certificates", group: "Access" },
  { value: "sla", label: "SLA" },
  { value: "journal", label: "Journal", group: "Records" },
  { value: "history", label: "Change log", group: "Records" },
]
/** `name[a,b]` for a group, `*x` for a pinned tab. */
const shape = (pins: string[] = []) =>
  buildBar(TABS, pins).map((e) =>
    e.kind === "group"
      ? `${e.name}[${e.tabs.map((t) => t.value)}]`
      : `${e.pinned ? "*" : ""}${e.tab.value}`
  )

describe("buildBar", () => {
  it("puts tabs in their groups, and a group of one on the bar", () => {
    expect(shape()).toEqual([
      "overview",
      "Monitoring[monitoring,snmp]",
      "certificates",
      "sla",
      "Records[journal,history]",
    ])
  })

  it("moves pinned tabs before the first group, in the order they were pinned", () => {
    expect(shape(["history", "snmp"])).toEqual([
      "overview",
      "*history",
      "*snmp",
      "monitoring",
      "certificates",
      "sla",
      "journal",
    ])
  })

  it("drops a group whose tabs are all pinned", () => {
    expect(shape(["monitoring", "snmp"])).not.toContain("Monitoring[]")
    expect(shape(["monitoring", "snmp"]).slice(0, 3)).toEqual([
      "overview",
      "*monitoring",
      "*snmp",
    ])
  })

  it("keeps a group named after its main tab before the pins", () => {
    const tabs = [
      { value: "components", label: "Components", group: "Components" },
      { value: "photo", label: "Photo ports", group: "Components" },
      ...TABS,
    ]
    expect(
      buildBar(tabs, ["snmp"])
        .map((e) => e.key)
        .slice(0, 3)
    ).toEqual(["group:Components", "overview", "snmp"])
  })

  it("ignores a pin on a tab this object doesn't have", () => {
    expect(shape(["sensors", "overview"])).toEqual(shape())
  })
})

describe("overflowing", () => {
  const widths = [100, 100, 100, 100]
  it("keeps everything that fits, without room for More", () => {
    expect(overflowing(widths, 0, 412, 60, 4)).toEqual([])
  })
  it("drops from the end and leaves room for More", () => {
    expect(overflowing(widths, 0, 411, 60, 4)).toEqual([3])
    expect(overflowing(widths, 0, 300, 60, 4)).toEqual([2, 3])
  })
  it("never drops the open tab", () => {
    expect(overflowing(widths, 3, 300, 60, 4)).toEqual([1, 2])
    expect(overflowing(widths, 3, 50, 60, 4)).toEqual([0, 1, 2])
  })
  it("doesn't let a short entry jump the queue", () => {
    expect(overflowing([100, 100, 100, 10], 0, 280, 60, 4)).toEqual([2, 3])
  })
})

describe("headingInto", () => {
  const menu = { left: 100, right: 300, top: 50 }
  it("is true on the way down to the menu, false along the bar", () => {
    expect(headingInto({ x: 180, y: 20 }, { x: 200, y: 32 }, menu)).toBe(true)
    expect(headingInto({ x: 180, y: 20 }, { x: 200, y: 20 }, menu)).toBe(false)
    expect(headingInto({ x: 180, y: 20 }, { x: 260, y: 24 }, menu)).toBe(false)
  })
})
