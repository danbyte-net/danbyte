// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { RoleChip } from "@/components/role-chip"

afterEach(cleanup)

describe("RoleChip", () => {
  it.each(["7e57c2", "#7e57c2"])("paints a color saved as %s", (color) => {
    render(
      <RoleChip role={{ name: "Access", color, text_color: "", icon: "" }} />
    )
    expect(screen.getByText("Access").style.backgroundColor).toBe(
      "rgb(126, 87, 194)"
    )
  })
})
