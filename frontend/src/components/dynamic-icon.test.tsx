// @vitest-environment jsdom
import { existsSync, readdirSync } from "node:fs"
import { join } from "node:path"
import { render } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { RENAMED_ICONS } from "@/lib/lucide-renamed"
import { ICON_NAMES, NamedIcon, isValidIconName } from "./dynamic-icon"

const SVGS = join(process.cwd(), "../api/lucide")

describe("icons by name", () => {
  it("draws every name that could have been picked before", () => {
    const old = Object.keys(RENAMED_ICONS)
    expect(old.length).toBeGreaterThan(60)
    expect(old.filter((n) => !isValidIconName(n))).toEqual([])
    const { container } = render(<NamedIcon name="building-2" />)
    expect(container.querySelector("svg")).toBeTruthy()
  })

  it("offers the new names only", () => {
    expect(ICON_NAMES).toContain("building-complex")
    expect(ICON_NAMES).not.toContain("building-2")
  })

  // scripts/lucide_svgs.mjs writes the missing ones.
  it("offers nothing the server can't draw on a PDF", () => {
    expect(existsSync(SVGS)).toBe(true)
    const files = new Set(readdirSync(SVGS))
    expect(ICON_NAMES.filter((n) => !files.has(`${n}.svg`))).toEqual([])
  })
})
