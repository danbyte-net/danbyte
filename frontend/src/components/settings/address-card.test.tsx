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

import { AddressCard, LinksMissing, offered } from "./address-card"

afterEach(cleanup)

const api = vi.fn()
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (...a: unknown[]) => api(...a),
}))

const settings = (over: object) => ({
  public_base_url: "",
  links_to: "",
  address_proposed: "",
  ...over,
})

function show(data: object) {
  api.mockResolvedValue(data)
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AddressCard />
    </QueryClientProvider>
  )
}

describe("AddressCard", () => {
  beforeEach(() => api.mockReset())

  it("says that links are missing and sets the offered address in one press", async () => {
    show(settings({ address_proposed: "https://danbyte.acme.com" }))
    expect(await screen.findByText("Links are missing")).toBeTruthy()
    fireEvent.click(
      screen.getByRole("button", { name: "Use https://danbyte.acme.com" })
    )
    await waitFor(() =>
      expect(api.mock.calls.some((c) => c[1]?.method === "PUT")).toBe(true)
    )
    const put = api.mock.calls.find((c) => c[1]?.method === "PUT")!
    expect(JSON.parse(put[1].body).public_base_url).toBe(
      "https://danbyte.acme.com"
    )
  })

  it("offers nothing the server doesn't", async () => {
    show(settings({}))
    await screen.findByText("Links are missing")
    expect(screen.queryByRole("button", { name: /^Use/ })).toBeNull()
  })

  it("is quiet once it is set", async () => {
    show(
      settings({
        public_base_url: "https://danbyte.acme.com",
        links_to: "https://danbyte.acme.com",
      })
    )
    expect(
      await screen.findByDisplayValue("https://danbyte.acme.com")
    ).toBeTruthy()
    expect(screen.queryByText("Links are missing")).toBeNull()
  })
})

describe("offered", () => {
  it("takes the port of the address bar for the same host only", () => {
    const here = new URL("https://192.0.2.10:8443/settings/email")
    expect(offered("https://192.0.2.10", here)).toBe("https://192.0.2.10:8443")
    expect(offered("https://danbyte.acme.com", here)).toBe(
      "https://danbyte.acme.com"
    )
    expect(offered("", here)).toBe("")
  })
})

describe("LinksMissing", () => {
  it("shows only while the address is known to be missing", () => {
    const { rerender } = render(<LinksMissing linksTo={undefined} />)
    expect(screen.queryByText("Links are missing")).toBeNull()
    rerender(<LinksMissing linksTo="" />)
    expect(screen.getByText("Links are missing")).toBeTruthy()
  })
})
