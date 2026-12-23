// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react"
import { Server } from "lucide-react"
import type { ComponentProps } from "react"
import { afterEach, describe, expect, it } from "vitest"

import { SidePanelPreview } from "@/components/settings/sidebar-card"

type Menu = ComponentProps<typeof SidePanelPreview>["menu"]

const section = (id: string, label: string, pages: string[]) => ({
  id,
  label,
  icon: Server,
  clusters: [
    {
      label: `${label} heading`,
      items: pages.map((title) => ({
        id: `/${title}`,
        title,
        url: `/${title}`,
        icon: Server,
      })),
    },
  ],
})

const menu = {
  main: [
    section("dcim", "DCIM", ["Devices"]),
    section("ipam", "IPAM", ["VRFs"]),
  ],
  bottom: [
    {
      kind: "section",
      id: "governance",
      section: section("governance", "Governance", ["Jobs"]),
    },
  ],
} as unknown as Menu

describe("the preview of the side panel menu", () => {
  afterEach(cleanup)

  it("shows the sections, and the pages of one beside them", () => {
    render(<SidePanelPreview menu={menu} opened={null} />)
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "DCIM",
      "IPAM",
      "Governance",
    ])
    const pages = screen.getByRole("group", { name: "Pages of DCIM" })
    expect(within(pages).getByText("Devices")).toBeTruthy()
    expect(screen.queryByText("VRFs")).toBeNull()
  })

  it("changes with a click, and with the section opened in the list", () => {
    const { rerender } = render(<SidePanelPreview menu={menu} opened={null} />)
    fireEvent.click(screen.getByRole("button", { name: "Governance" }))
    expect(
      screen.getByRole("group", { name: "Pages of Governance" })
    ).toBeTruthy()
    rerender(<SidePanelPreview menu={menu} opened="ipam" />)
    expect(screen.getByRole("group", { name: "Pages of IPAM" })).toBeTruthy()
  })

  it("falls back to the first section when the one shown is hidden", () => {
    const { rerender } = render(<SidePanelPreview menu={menu} opened="ipam" />)
    rerender(
      <SidePanelPreview
        menu={{ ...menu, main: menu.main.slice(0, 1) }}
        opened="ipam"
      />
    )
    expect(screen.getByRole("group", { name: "Pages of DCIM" })).toBeTruthy()
  })
})
