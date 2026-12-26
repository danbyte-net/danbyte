// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { UpgradeBar, showsUpgrade } from "./upgrade-bar"
import { looksStuck, stepText } from "@/lib/upgrade-status"
import type { UpgradeProgress } from "@/lib/upgrade-status"

const api = vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(() =>
  Promise.resolve({})
)
vi.mock("@/lib/api", async (original) => ({
  ...(await original()),
  api: (path: string, init?: RequestInit) => api(path, init),
}))
let admin = true
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canManageDeployment: admin }),
}))

const client = new QueryClient()
const ui = (status: UpgradeProgress, restarting = false) => (
  <QueryClientProvider client={client}>
    <UpgradeBar status={status} restarting={restarting} />
  </QueryClientProvider>
)

const download: UpgradeProgress = {
  state: "running",
  active: true,
  step: "download",
  pct: 12,
  version_to: "v0.23.0",
  can_cancel: true,
  download: { done: 217_000_000, total: 515_000_000 },
}

beforeEach(() => {
  admin = true
  api.mockClear()
})
afterEach(cleanup)

it("counts the download and can cancel it", async () => {
  render(ui(download))
  expect(screen.getByText("Downloading 217 of 515 MB…")).toBeTruthy()
  expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe(
    "12"
  )
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
  await screen.findByRole("button", { name: "Cancelling…" })
  expect(api).toHaveBeenCalledWith("/api/system/upgrade/cancel/", {
    method: "POST",
  })
})

it("has no Cancel after the download, or for others than administrators", () => {
  const { rerender } = render(ui({ ...download, step: "migrate" }))
  expect(screen.getByText("Updating the database…")).toBeTruthy()
  expect(screen.queryByRole("button")).toBeNull()
  admin = false
  rerender(ui(download))
  expect(screen.queryByRole("button")).toBeNull()
})

it("says that Danbyte restarts while it does not answer", () => {
  render(ui({ ...download, step: "start" }, true))
  expect(screen.getByText("Danbyte is restarting…")).toBeTruthy()
})

it("offers a reload only where the upgrade was seen", () => {
  const done = { ...download, state: "done", active: false, step: "done" }
  const { container, unmount } = render(ui(done))
  expect(container.innerHTML).toBe("")
  unmount()
  const seen = render(ui(download))
  seen.rerender(ui(done))
  expect(screen.getByText("Upgraded to v0.23.0")).toBeTruthy()
  expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy()
})

it("shows a failure to everybody, for a day", () => {
  const failed: UpgradeProgress = {
    ...download,
    state: "failed",
    active: false,
    error: "The download stopped.",
    finished_at: Date.now() / 1000 - 60,
    outcome: {
      code: "unchanged",
      database: "unchanged",
      services: "running",
      backup: "",
    },
  }
  render(ui(failed))
  expect(
    screen.getByText("Upgrade to v0.23.0 failed. Nothing was changed.")
  ).toBeTruthy()
  expect(screen.getByText("Downloading: The download stopped.")).toBeTruthy()
  expect(showsUpgrade({ ...failed, finished_at: 1_000_000 })).toBe(false)
  expect(showsUpgrade({ ...failed, cancelled: true })).toBe(false)
})

it("reads the status of an older release", () => {
  render(ui({ state: "running", step: "deploy", pct: 40 }))
  expect(screen.getByText("Installing the new version…")).toBeTruthy()
  expect(stepText({ state: "running", step: "launching" })).toBe("Starting")
  expect(stepText({ state: "running", step: "something" })).toBe("something")
  expect(
    stepText({
      ...download,
      download: { done: 1e6, total: 9e6, retrying: true },
    })
  ).toBe("Downloading 1 of 9 MB. Connection lost, trying again")
})

it("offers to clear only an upgrade that was cut off", () => {
  const now = Date.now() / 1000
  const run = { state: "running", active: true, started_at: now - 60 }
  expect(looksStuck(undefined)).toBe(false)
  expect(looksStuck({ state: "idle", active: false })).toBe(false)
  expect(looksStuck(run)).toBe(false)
  expect(looksStuck({ ...download, started_at: now - 7200 })).toBe(false)
  // Its process is gone, its lock is left behind, or it takes too long.
  expect(looksStuck({ ...run, active: false })).toBe(true)
  expect(looksStuck({ state: "failed", active: true })).toBe(true)
  expect(looksStuck({ ...run, started_at: now - 3600 })).toBe(true)
})
