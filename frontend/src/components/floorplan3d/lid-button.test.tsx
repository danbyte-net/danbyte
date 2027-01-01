// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { lidShown } from "@/lib/rack-pathways"
import { setCableWaysMode } from "@/lib/cable-ways-pref"

import { LidButton } from "./lid-button"
import type { ScenePathway } from "./way-geometry"

const apiMock = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ canDo: () => true }) }))
vi.mock("@/components/change-sets/write-gate", () => ({
  WriteGate: ({ children }: { children: React.ReactNode }) => children,
}))

const show = (p: Partial<ScenePathway>) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <LidButton
        rackId="r1"
        pathway={{ id: "row", key: "k", has_lid: true, ...p } as ScenePathway}
      />
    </QueryClientProvider>
  )
const sent = () => {
  const [url, init] = apiMock.mock.calls.at(-1) as [string, RequestInit]
  return [init.method, url, JSON.parse(String(init.body))]
}

afterEach(() => {
  cleanup()
  setCableWaysMode("show")
})

describe("a cable manager's lid", () => {
  it("is off on auto while cables show", () => {
    expect(lidShown("", "show")).toBe(false)
    expect(lidShown("auto", "hide")).toBe(true)
    expect(lidShown("on", "show")).toBe(true)
    expect(lidShown("off", "hide")).toBe(false)
  })

  it("goes on and off with the button, by what the view shows", async () => {
    show({ lid: "" })
    fireEvent.click(screen.getByText("Put lid on"))
    await waitFor(() =>
      expect(sent()).toEqual([
        "PATCH",
        "/api/rack-pathways/row/",
        { lid: "on" },
      ])
    )
    cleanup()
    // Its rack type's: a row of the rack is made for it.
    show({ lid: "on", id: null })
    fireEvent.click(screen.getByText("Take lid off"))
    await waitFor(() =>
      expect(sent()).toEqual([
        "POST",
        "/api/rack-pathways/",
        { rack_id: "r1", key: "k", lid: "off" },
      ])
    )
  })

  it("has no button without a lid", () => {
    show({ has_lid: false })
    expect(screen.queryByRole("button")).toBeNull()
  })
})
