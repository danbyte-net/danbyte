// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ObjectNumbersCard } from "./object-numbers-card"
import { LevelCard, ownSettingsText } from "./levels"

const held = { user: true, site: false, tenant: true, deployment: true }
let me: Record<string, unknown>
let scope: string | undefined
let tenant: Record<string, unknown>
const sent: { url: string; body: unknown }[] = []

vi.mock("./use-settings-scopes", () => ({ useSettingsScopes: () => held }))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me }) }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useSearch: () => ({ scope }),
}))
vi.mock("@/components/change-sets/write-gate", async (orig) => ({
  ...(await orig<object>()),
  PageGate: ({ children }: { children: ReactNode }) => <>{children}</>,
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (url: string, init?: RequestInit) => {
    if (init?.body) {
      const body = JSON.parse(init.body as string) as Record<string, unknown>
      sent.push({ url, body })
      if (url.includes("tenant")) Object.assign(tenant, body)
    }
    return Promise.resolve(
      url.includes("own-values")
        ? { human_ids: tenant.override_human_ids ? ["Acme"] : [] }
        : url.includes("tenant")
          ? { ...tenant, deployment_defaults: { human_ids_enabled: true } }
          : { human_ids_enabled: true }
    )
  },
}))

beforeEach(() => {
  Object.assign(held, { tenant: true, deployment: true, site: false })
  me = { active_tenant: { name: "Acme" }, one_tenant: false }
  scope = undefined
  tenant = { override_human_ids: false, human_ids_enabled: false }
  sent.length = 0
})
afterEach(cleanup)

const show = (node: ReactNode = <ObjectNumbersCard />) =>
  render(
    <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>
  )
const tick = () => screen.findByRole("checkbox", { name: /object numbers/i })
const level = (name: string) => screen.findByRole("radio", { name })
const save = () =>
  fireEvent.click(screen.getByRole("button", { name: /save/i }))

describe("a card with levels", () => {
  it("opens on the level that counts", async () => {
    show()
    expect((await level("All tenants")).getAttribute("aria-checked")).toBe(
      "true"
    )
    cleanup()
    tenant.override_human_ids = true
    show()
    expect((await level("Acme")).getAttribute("aria-checked")).toBe("true")
  })

  it("opens where a link asks", async () => {
    scope = "tenant"
    show()
    expect((await level("Acme")).getAttribute("aria-checked")).toBe("true")
  })

  it("says who does not follow all tenants", async () => {
    tenant.override_human_ids = true
    show()
    fireEvent.click(await level("All tenants"))
    expect(await screen.findByText("Acme has its own settings.")).toBeTruthy()
  })

  it("shows the default, shut, until the tenant has its own", async () => {
    held.deployment = false
    show()
    const box = await tick()
    expect(box.getAttribute("aria-checked")).toBe("true")
    expect(box.closest("fieldset")?.disabled).toBe(true)
    expect(
      screen.getByText("Off uses the settings for all tenants.")
    ).toBeTruthy()

    // Own settings start as what counted; only then can they change.
    fireEvent.click(screen.getByRole("switch", { name: "Own settings" }))
    expect((await tick()).closest("fieldset")?.disabled).toBe(false)
    fireEvent.click(await tick())
    save()
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].body).toEqual({
      human_ids_enabled: false,
      override_human_ids: true,
    })
  })

  it("goes back to the default with the switch alone", async () => {
    tenant.override_human_ids = true
    show()
    fireEvent.click(await screen.findByRole("switch", { name: "Own settings" }))
    save()
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].body).toEqual({ override_human_ids: false })
  })

  it("sends only what changed", async () => {
    type Two = { a: number; b: number }
    const put = vi.fn(() => Promise.resolve())
    show(
      <LevelCard<Two>
        title="Two"
        stores={{ deployment: { data: { a: 1, b: 2 }, save: put } }}
      >
        {(f) => <button onClick={() => f.set("a", 5)}>change</button>}
      </LevelCard>
    )
    fireEvent.click(await screen.findByText("change"))
    save()
    await waitFor(() => expect(put).toHaveBeenCalledWith({ a: 5 }, undefined))
  })

  it("is not there for somebody who holds none of its levels", () => {
    Object.assign(held, { tenant: false, deployment: false })
    const { container } = show()
    expect(container.textContent).toBe("")
  })
})

describe("with one tenant", () => {
  beforeEach(() => {
    me.one_tenant = true
  })

  it("has no level, and sets the value for all: a second tenant follows it", async () => {
    show()
    fireEvent.click(await tick())
    expect(screen.queryByRole("radio")).toBeNull()
    expect(screen.queryByRole("switch")).toBeNull()
    expect(screen.queryByText("All tenants")).toBeNull()
    save()
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].url).toContain("/deployment/")
  })

  it("hides no second value: own settings from before still show", async () => {
    tenant.override_human_ids = true
    show()
    expect((await level("Acme")).getAttribute("aria-checked")).toBe("true")
  })
})

describe("the names of tenants with their own", () => {
  it("counts the rest", () => {
    expect(ownSettingsText(["A", "B"])).toBe("A and B have their own settings.")
    expect(ownSettingsText(["A", "B", "C", "D", "E"])).toBe(
      "A, B, C and 2 more have their own settings."
    )
  })
})
