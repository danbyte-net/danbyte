// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

import { useFirstPaintPrefs } from "./first-paint-prefs"
import { previewMenuSpacing, useMenuSpacing } from "./menu-spacing"

const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", () => ({ api }))

/** The app's gate, and the menu behind it. Every spacing drawn is noted. */
let drawn: string[] = []
function Menu() {
  const spacing = useMenuSpacing()
  drawn.push(spacing)
  return <nav data-menu-spacing={spacing}>menu</nav>
}
function App({ user }: { user: number }) {
  return useFirstPaintPrefs(user) ? <Menu /> : <p>splash</p>
}
const open = (user = 1) =>
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <App user={user} />
    </QueryClientProvider>
  )
const spacing = () => screen.getByText("menu").dataset.menuSpacing

beforeEach(() => {
  localStorage.clear()
  drawn = []
  api.mockResolvedValue({ values: { menu_spacing: "compact" } })
})
afterEach(() => {
  cleanup()
  act(() => previewMenuSpacing(null))
})

describe("menu spacing (#589)", () => {
  it("waits for the preference the first time, and never draws the other", async () => {
    open()
    expect(screen.getByText("splash")).toBeTruthy()
    await waitFor(() => expect(spacing()).toBe("compact"))
    expect(new Set(drawn)).toEqual(new Set(["compact"]))
  })

  it("draws at once where this browser has seen it", async () => {
    open()
    await waitFor(() => expect(spacing()).toBe("compact"))
    cleanup()
    drawn = []
    api.mockReturnValue(new Promise(() => {}))
    open()
    expect(spacing()).toBe("compact")
    expect(new Set(drawn)).toEqual(new Set(["compact"]))
  })

  it("does not lend one person's spacing to the next at the same computer", async () => {
    open(1)
    await waitFor(() => expect(spacing()).toBe("compact"))
    cleanup()
    drawn = []
    api.mockResolvedValue({ values: { menu_spacing: "comfortable" } })
    open(2)
    expect(screen.getByText("splash")).toBeTruthy()
    await waitFor(() => expect(spacing()).toBe("comfortable"))
    expect(drawn).not.toContain("compact")
  })

  it("opens anyway when the preferences cannot be read", async () => {
    api.mockRejectedValue(new Error("down"))
    open()
    await waitFor(() => expect(spacing()).toBe("comfortable"))
  })

  it("follows the pick in Preferences until it is saved or left", async () => {
    open()
    await waitFor(() => expect(spacing()).toBe("compact"))
    act(() => previewMenuSpacing("comfortable"))
    expect(spacing()).toBe("comfortable")
    act(() => previewMenuSpacing(null))
    expect(spacing()).toBe("compact")
  })
})
