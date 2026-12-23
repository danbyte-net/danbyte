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
import { afterEach, describe, expect, it, vi } from "vitest"

import { AssignToSiteButton } from "./local-catalog"

const calls: string[] = []
let used: unknown

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (url: string) => {
    calls.push(url)
    return Promise.resolve(url.includes("used-elsewhere") ? used : {})
  },
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => vi.fn(),
  useRouterState: () => ({}),
}))
vi.mock("@/lib/use-site-options", async (orig) => ({
  ...(await orig<object>()),
  useSiteOptions: () => ({ options: [{ id: "b", name: "site-02" }] }),
}))
vi.mock("@/components/forms", async (orig) => ({
  ...(await orig<object>()),
  FormCombobox: ({ onChange }: { onChange: (v: string) => void }) => (
    <button type="button" onClick={() => onChange("b")}>
      pick site
    </button>
  ),
}))

afterEach(() => {
  cleanup()
  calls.length = 0
})

function show(copy?: object) {
  const wrap = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={new QueryClient()}>
      {children}
    </QueryClientProvider>
  )
  render(
    <AssignToSiteButton
      endpoint="/api/device-roles/"
      entry={{ id: "r", name: "Core" }}
      invalidate={[]}
      copy={copy}
    />,
    { wrapper: wrap }
  )
  fireEvent.click(screen.getByRole("button", { name: "Make local" }))
  fireEvent.click(screen.getByText("pick site"))
}

describe("Make local", () => {
  it("says who uses the entry elsewhere and offers a copy", async () => {
    used = {
      total: 3,
      hidden: false,
      sites: [
        { id: "a", name: "site-01", uses: [{ type: "devices", count: 3 }] },
      ],
    }
    show({})
    expect(await screen.findByText("site-01")).toBeTruthy()
    expect(screen.getByText("3 devices")).toBeTruthy()
    expect(screen.getByRole("button", { name: "Keep global" })).toBeTruthy()
    expect(
      screen.getByRole("button", { name: "Make a local copy" })
    ).toBeTruthy()
    expect(calls.some((c) => c.includes("assign-site"))).toBe(false)
  })

  it("assigns an entry nobody else uses", async () => {
    used = { total: 0, hidden: false, sites: [] }
    show()
    const go = await waitFor(() => {
      const b = screen
        .getAllByRole("button", { name: "Make local" })
        .find((x) => x.getAttribute("type") === "submit") as HTMLButtonElement
      expect(b.disabled).toBe(false)
      return b
    })
    fireEvent.click(go)
    await waitFor(() =>
      expect(calls).toContain("/api/device-roles/r/assign-site/")
    )
  })
})
