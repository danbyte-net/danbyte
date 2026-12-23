// @vitest-environment jsdom
import type { ReactNode } from "react"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { KeptBy } from "./kept-by"

const { state } = vi.hoisted(() => ({ state: { in: "", admin: false } }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    canManageDeployment: state.admin,
    me: {
      secret_store: {
        in: state.in,
        stores: { local: "Danbyte's encrypted store", vault: "Vault" },
      },
    },
  }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children, to }: { children?: ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
}))

afterEach(cleanup)

const text = () => document.body.textContent

describe("KeptBy", () => {
  it("names the store in use", () => {
    for (const name of [
      "Danbyte's encrypted store",
      "Vault",
      "Azure Key Vault",
    ]) {
      state.in = name
      render(<KeptBy />)
      expect(text()).toBe(`Kept by DanbyteIn ${name}`)
      cleanup()
    }
  })

  it("names the one a secret was written to, else a path of one's own", () => {
    state.in = "Azure Key Vault"
    render(<KeptBy store="vault" />)
    expect(text()).toContain("In Vault")
    cleanup()
    render(<KeptBy managed={false} />)
    expect(text()).toBe("Read from a path you manage")
    cleanup()
    render(<KeptBy inDatabase />)
    expect(text()).toContain("In Danbyte's encrypted store")
  })

  it("says when none is set up, with a way there for who may", () => {
    state.in = ""
    render(<KeptBy />)
    expect(text()).toContain("An administrator has to")
    expect(screen.queryByRole("link")).toBeNull()
    cleanup()
    state.admin = true
    render(<KeptBy />)
    expect(screen.getByRole("link").getAttribute("href")).toBe(
      "/settings/security"
    )
  })
})
