// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import type { StatusMini } from "@/lib/api"
import { PowerBadge, powerDiffers } from "./power-badge"

afterEach(cleanup)

const badge = (state: string | null) => {
  const { container } = render(<PowerBadge state={state} />)
  return container.querySelector<HTMLElement>("[data-slot=badge]")
}

describe("PowerBadge (#514)", () => {
  it.each([
    ["running", "success", "Powered on"],
    ["suspended", "warning", "Suspended"],
    ["paused", "warning", "Paused"],
    ["stopped", "outline", "Powered off"],
    ["unknown", "outline", "Unknown"],
  ])("colours %s as %s", (state, variant, label) => {
    const el = badge(state)
    expect(el?.dataset.variant).toBe(variant)
    expect(el?.textContent).toBe(label)
  })

  it("renders nothing for a VM no sync tracks", () => {
    expect(badge(null)).toBeNull()
  })
})

describe("a VM its source no longer lists", () => {
  it("says so, and not how its power was", () => {
    const { container } = render(
      <PowerBadge
        state="running"
        missingSince="2026-12-28T03:10:32Z"
        source="Azure"
      />
    )
    const el = container.querySelector<HTMLElement>("[data-variant]")
    expect(el?.dataset.variant).toBe("warning")
    expect(container.textContent).toBe("Not present")
  })
})

describe("power against status", () => {
  const status = (slug: string) => ({ slug, name: slug }) as StatusMini
  it("says when the two go against each other", () => {
    expect(powerDiffers("stopped", status("active"))).toMatch(/server is off/)
    expect(powerDiffers("running", status("offline"))).toMatch(/is running/)
  })
  it("is silent otherwise", () => {
    expect(powerDiffers("running", status("active"))).toBe("")
    expect(powerDiffers("stopped", status("planned"))).toBe("")
    expect(powerDiffers("migrating", status("active"))).toBe("")
    expect(powerDiffers("stopped", null)).toBe("")
  })
})
