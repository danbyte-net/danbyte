// @vitest-environment jsdom
import { describe, expect, it } from "vitest"

import type { SiteMapSite } from "@/lib/api"
import { riskText } from "@/lib/site-overview"
import { riskSummary } from "./cluster"
import { siteIcon } from "./map-icons"

const SITE = {
  id: "s1",
  name: "Aarhus",
  color: "#123456",
  icon: "",
  check: "down",
  device_count: 0,
} as unknown as SiteMapSite
const html = (risk?: "high") =>
  String(siteIcon(SITE, { mini: true, risk }).options.html)

describe("site markers by risk", () => {
  it("fill the pin by risk and leave monitoring out", () => {
    expect(html()).toContain("#123456")
    expect(html()).toContain("box-shadow")
    expect(html("high")).toContain("background:var(--color-red-500)")
    expect(html("high")).not.toContain("#123456")
    expect(html("high")).not.toContain("box-shadow")
  })

  it("say the level in words", () => {
    expect(riskText("high")).toBe("High risk")
    expect(riskText("no_data")).toBe("No data")
    expect(riskSummary(["low", undefined, "high", "high"])).toBe(
      "2 High, 1 Low"
    )
    expect(riskSummary([undefined])).toBe("")
  })
})
