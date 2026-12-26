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

import type { InventoryProfile } from "@/lib/api"
import { ProfileDialog } from "@/components/discovery/profile-dialog"
import { kindsLabel } from "@/components/discovery/profile-kinds"

const apiMock = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", async (orig) => ({
  ...(await orig<object>()),
  useMe: () => ({ canDo: () => false, me: {} }),
}))

vi.mock("@/lib/save-object", async (orig) => ({
  ...(await orig<object>()),
  usePlanTarget: () => null,
}))

vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)

let logins = true

const open = (profile: InventoryProfile | null, addSoftware = false) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ProfileDialog
        open
        onOpenChange={() => {}}
        profile={profile}
        addSoftware={addSoftware}
      />
    </QueryClientProvider>
  )

const box = (name: RegExp) =>
  screen.getByRole<HTMLButtonElement>("checkbox", { name })
const on = (name: RegExp) => box(name).getAttribute("aria-checked") === "true"
const PORTS = /^Open ports/
const SOFTWARE = /^Installed software/

const sent = () => {
  const call = apiMock.mock.calls.find(
    ([, o]) => (o as RequestInit | undefined)?.method
  )
  return JSON.parse((call![1] as RequestInit).body as string) as Record<
    string,
    unknown
  >
}

beforeEach(() => {
  logins = true
  apiMock.mockReset()
  apiMock.mockImplementation((url: string) =>
    Promise.resolve(
      url.includes("settings")
        ? { logins, nmap: { enabled: false } }
        : { results: [], count: 0 }
    )
  )
})
afterEach(cleanup)

describe("what a profile does", () => {
  it("is both for a new one when there is a login", async () => {
    open(null)
    await waitFor(() => expect(on(SOFTWARE)).toBe(true))
    expect(on(PORTS)).toBe(true)
    screen.getByText(/Doesn't log in/)
    screen.getByLabelText(/^Ports/)
    screen.getByLabelText(/^Per-host timeout/)
    // Only the fields of what is ticked.
    fireEvent.click(box(PORTS))
    expect(screen.queryByLabelText(/^Ports/)).toBeNull()
    fireEvent.change(screen.getByLabelText(/^Name/), {
      target: { value: "Office" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Create" }))
    await waitFor(() => expect(sent().kinds).toEqual(["inventory"]))
    expect(sent()).not.toHaveProperty("ports")
  })

  it("is only the ports without a login", async () => {
    logins = false
    open(null)
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect([on(PORTS), on(SOFTWARE)]).toEqual([true, false])
    expect(screen.queryByLabelText(/^Per-host timeout/)).toBeNull()
  })

  it("asks for a new authorisation when software comes with it", () => {
    const p = {
      id: "p",
      name: "Ports",
      kinds: ["service_scan"],
      ports: [],
      authorisation: "Change 42",
      scope: {},
    } as unknown as InventoryProfile
    open(p, true)
    expect([on(PORTS), on(SOFTWARE)]).toEqual([true, true])
    screen.getByText(/more than was authorised/)
    fireEvent.click(box(SOFTWARE))
    expect(screen.queryByText(/more than was authorised/)).toBeNull()
  })

  it("reads as a line", () => {
    expect(kindsLabel(["inventory", "service_scan"])).toBe(
      "Open ports and installed software"
    )
  })
})
