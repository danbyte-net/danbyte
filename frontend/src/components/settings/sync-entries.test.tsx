// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, expect, it, vi } from "vitest"

import { SyncEntries } from "./sync-entries"

const { api, me } = vi.hoisted(() => ({
  api: vi.fn(),
  me: { is_superuser: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  api,
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me }) }))

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SyncEntries />
    </QueryClientProvider>
  )

beforeEach(() => {
  api.mockReset()
  me.is_superuser = true
})

it("shows what goes before it removes", async () => {
  api.mockResolvedValue({
    state: "ready",
    entries: 430000,
    bytes: 1024,
    kinds: [{ label: "DNS zone", entries: 430000, bytes: 1024 }],
  })
  show()
  fireEvent.click(await screen.findByRole("button", { name: "Remove…" }))
  screen.getByText("DNS zone")
  expect(api).toHaveBeenCalledTimes(1)
  api.mockResolvedValue({ state: "removing", removed: 5000, total: 430000 })
  fireEvent.click(screen.getByRole("button", { name: "Remove" }))
  await waitFor(() =>
    expect(api).toHaveBeenCalledWith("/api/system/sync-entries/", {
      method: "POST",
    })
  )
  await screen.findByText(/entries of syncs removed…/)
})

it("asks nothing for anybody but a superuser", () => {
  me.is_superuser = false
  show()
  expect(api).not.toHaveBeenCalled()
})
