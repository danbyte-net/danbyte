// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"

import { Route } from "./preferences"
import { SettingsCard, cardAnchor } from "@/components/settings/settings-card"
import { SETTINGS_CARDS, tabOfCard } from "@/lib/settings-catalog"

// The cards that read the server, as their titles: what is under test is where
// each one is.
const card = vi.hoisted(() => (title: string) => () => (
  <SettingsCard title={title}>{title}</SettingsCard>
))
vi.mock("@/components/settings/picture-card", () => ({
  PictureCard: card("Picture"),
}))
vi.mock("@/components/settings/working-hours-card", () => ({
  WorkingHoursCard: card("Working hours"),
}))
vi.mock("@/components/settings/sidebar-card", () => ({
  SidebarCard: card("Sidebar"),
}))
vi.mock("@/components/password-section", () => ({
  PasswordSection: card("Password"),
}))
vi.mock("@/components/two-factor-section", () => ({
  TwoFactorSection: card("Two-factor authentication"),
}))
vi.mock("@/components/logins/my-logins-card", () => ({
  MyLoginsCard: card("My logins"),
}))
vi.mock("@/components/api-tokens-section", () => ({
  ApiTokensSection: card("API tokens"),
}))
vi.mock("@/components/theme-provider", () => ({
  useTheme: () => ({ mode: "light", setMode: () => {} }),
}))
vi.mock("@/components/link-prefs-provider", () => ({
  useLinkPrefs: () => ({
    linkIcons: false,
    setLinkIcons: () => {},
    linkColor: "",
    setLinkColor: () => {},
  }),
}))
vi.mock("@/lib/use-user-prefs", () => ({
  useUserPrefs: () => ({
    values: { table_stripes: true },
    userSet: [],
    setPrefs: () => {},
    saving: false,
  }),
}))
vi.mock("@/lib/use-me", async (load) => ({
  ...(await load<object>()),
  useMe: () => ({ me: { username: "alice" }, canDo: () => true }),
}))
vi.mock("@/lib/use-timezones", () => ({ useTimezoneOptions: () => [] }))
vi.mock("@/lib/datetime", async (load) => ({
  ...(await load<object>()),
  useDateFormat: () => ({ settings: { one_timezone: false } }),
}))
vi.mock("@/lib/api", async (load) => ({
  ...(await load<object>()),
  api: () => Promise.resolve({}),
}))

beforeEach(() => {
  vi.stubGlobal("scrollTo", () => {})
  Element.prototype.scrollIntoView = () => {}
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

async function open(url: string) {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/preferences",
        component: Route.options.component,
      }),
      createRoute({
        getParentRoute: () => root,
        path: "/devices",
        component: () => <p>devices</p>,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: [url] }),
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  )
  await screen.findByRole(
    "heading",
    { name: "Preferences" },
    { timeout: 10_000 }
  )
  return router
}
const tab = (name: string | RegExp) => screen.getByRole("button", { name })
const current = () =>
  document.querySelector("nav [aria-current=page]")?.textContent
const inView = (title: string) => {
  const el = document.getElementById(cardAnchor(title))
  return !!el && !el.closest("[hidden]")
}
const searchOf = (r: Awaited<ReturnType<typeof open>>) =>
  r.state.location.search as { tab?: string }

const TABS: Record<string, string> = {
  display: "Display",
  profile: "Profile",
  menu: "Menu",
  "sign-in": "Sign-in & keys",
}
const MINE = SETTINGS_CARDS.filter((c) => c.page === "preferences")

describe("preferences in tabs", () => {
  it("has every card of the catalog under a tab", () => {
    for (const c of MINE)
      expect([c.key, tabOfCard("preferences", cardAnchor(c.label))]).toEqual([
        c.key,
        c.tab,
      ])
  })

  // Search results, mails, notices and the menu link by the card alone.
  it.each(MINE.map((c) => [c.label, c.tab]))(
    "opens a link to %s on its tab",
    async (label, t) => {
      const router = await open(`/preferences#${cardAnchor(label)}`)
      expect(inView(label)).toBe(true)
      expect(current()).toBe(TABS[t!])
      await waitFor(() => expect(searchOf(router).tab).toBe(t))
      expect(router.state.location.hash).toBe(cardAnchor(label))
    }
  )

  it("opens on Display, and keeps the tab in the address", async () => {
    const router = await open("/preferences?tab=nonsense")
    expect(current()).toBe("Display")
    fireEvent.click(tab("Menu"))
    await waitFor(() => expect(searchOf(router).tab).toBe("menu"))
    expect(inView("Sidebar")).toBe(true)
    expect(inView("Picture")).toBe(false)
  })

  it("leaves a linked card's tab when another is picked", async () => {
    const router = await open("/preferences#sidebar")
    fireEvent.click(tab("Display"))
    await waitFor(() => expect(current()).toBe("Display"))
    expect(router.state.location.hash).toBe("")
  })

  it("keeps what was changed in a tab, and says where it is", async () => {
    await open("/preferences?tab=display")
    const stripes = () => screen.getByLabelText("Striped table rows")
    fireEvent.click(stripes())
    expect(tab(/Display/).textContent).toContain("Unsaved")
    fireEvent.click(tab("Profile"))
    await waitFor(() => expect(inView("Picture")).toBe(true))
    expect(tab(/Display/).textContent).toContain("Unsaved")
    fireEvent.click(tab(/Display/))
    await waitFor(() => expect(inView("Tables")).toBe(true))
    expect(stripes().getAttribute("aria-checked")).toBe("false")
  })

  it("asks before the page is left with changes in any tab", async () => {
    const router = await open("/preferences?tab=display")
    fireEvent.click(screen.getByLabelText("Striped table rows"))
    fireEvent.click(tab("Profile"))
    await waitFor(() => expect(inView("Picture")).toBe(true))
    void router.navigate({ to: "/devices" })
    fireEvent.click(await screen.findByRole("button", { name: "Keep editing" }))
    expect(screen.queryByText("devices")).toBeNull()
    void router.navigate({ to: "/devices" })
    fireEvent.click(
      await screen.findByRole("button", { name: "Discard and leave" })
    )
    expect(await screen.findByText("devices")).toBeTruthy()
  })
})
