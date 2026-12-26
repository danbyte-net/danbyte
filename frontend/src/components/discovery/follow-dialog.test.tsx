// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { FollowDialog } from "./follow-dialog"

const answer = vi.hoisted(() => ({ profiles: [] as unknown[] }))
vi.mock("@/lib/api", async (original) => ({
  ...(await original<object>()),
  api: vi.fn(() =>
    Promise.resolve({
      profiles: answer.profiles,
      steps: { default: 2, max: 5 },
      limit: { default: 50, max: 200 },
    })
  ),
}))
vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
  useNavigate: () => () => undefined,
}))

afterEach(cleanup)

const open = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <FollowDialog device={{ id: "d1", name: "sw1" }} onClose={() => {}} />
    </QueryClientProvider>
  )

describe("Follow neighbours (#581)", () => {
  it("points to the profiles when none allows it", async () => {
    answer.profiles = []
    open()
    const link = await screen.findByText("Discovery profiles")
    expect(link.getAttribute("href")).toBe("/discovery")
    expect(screen.queryByRole("button", { name: "Follow" })).toBeNull()
  })

  it("starts with the one profile that can carry it", async () => {
    answer.profiles = [
      { id: "p1", name: "Switches", reason: "" },
      { id: "p2", name: "Lab", reason: "The profile is disabled." },
    ]
    open()
    const go = await screen.findByRole("button", { name: "Follow" })
    expect(go.hasAttribute("disabled")).toBe(false)
    expect(screen.getByText("Switches")).toBeTruthy()
  })
})
