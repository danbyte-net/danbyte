// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import {
  ReleasesCard,
  SecurityCard,
  StepsCard,
  VersionStatus,
} from "./upgrade-cards"
import type { SystemInfo, SystemUpdates, UpgradeNote } from "@/lib/api"

vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: {}, canManageDeployment: true }),
}))
vi.mock("@/components/settings/card-docs", () => ({ CardDocs: () => null }))

const show = (node: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>
  )

const release = (tag: string, is: Partial<SystemUpdates["releases"][0]>) => ({
  tag,
  name: tag,
  body: `Notes of ${tag}`,
  published_at: null,
  prerelease: false,
  has_binary: false,
  is_current: false,
  ...is,
})
const updates: SystemUpdates = {
  current: { version: "0.21.1", commit: "" },
  repo_url: "https://github.com/danbyte-net/danbyte",
  update_available: true,
  newest: "v0.22.0",
  releases: [
    release("v0.22.0", {}),
    release("v0.21.1", { is_current: true }),
    release("v0.21.0", { is_older: true }),
  ],
}
const info = {
  version: "0.21.1",
  self_upgrade_supported: true,
} as SystemInfo

const status = (u: Partial<SystemUpdates>, i: Partial<SystemInfo> = {}) => {
  const onUpgrade = vi.fn()
  show(
    <VersionStatus
      info={{ ...info, ...i }}
      updates={{ ...updates, ...u }}
      busy={false}
      onUpgrade={onUpgrade}
    />
  )
  return onUpgrade
}

afterEach(cleanup)

it("offers the newest release", () => {
  const onUpgrade = status({})
  expect(screen.getByText("Update available")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "Upgrade to v0.22.0" }))
  expect(onUpgrade).toHaveBeenCalledWith("v0.22.0")
})

it("says when there is nothing newer, no internet or no answer", () => {
  status({ newest: "" })
  expect(screen.getByText("Up to date")).toBeTruthy()
  expect(screen.queryByRole("button")).toBeNull()
  cleanup()
  status({ newest: undefined, releases: [], disabled: true })
  expect(screen.getByText(/no internet access/)).toBeTruthy()
  expect(screen.queryByText("Up to date")).toBeNull()
  cleanup()
  status({ newest: undefined, releases: [], error: "timeout" })
  expect(screen.getByText(/Could not reach the release source/)).toBeTruthy()
  expect(screen.queryByText("Up to date")).toBeNull()
})

it("has the commands and no button in Docker", () => {
  status({}, { self_upgrade_supported: false })
  expect(screen.getByText(/checkout v0.22.0\s+docker compose/)).toBeTruthy()
  expect(screen.queryByRole("button")).toBeNull()
})

it("has no way back to an older release, and none while one runs", () => {
  const card = (why?: string) =>
    show(
      <ReleasesCard
        updates={updates}
        loading={false}
        busy={false}
        why={why}
        onUpgrade={() => {}}
      />
    )
  card()
  expect(screen.getAllByRole("button", { name: "Upgrade" })).toHaveLength(1)
  // The newest is open, the others open with a click.
  expect(screen.getByText("Notes of v0.22.0")).toBeTruthy()
  expect(screen.queryByText("Notes of v0.21.0")).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "v0.21.0" }))
  expect(screen.getByText("Notes of v0.21.0")).toBeTruthy()
  cleanup()
  card("An upgrade is running.")
  expect(
    screen.getByRole("button", { name: "Upgrade" }).hasAttribute("disabled")
  ).toBe(true)
})

it("shows one line a step, the first one open", () => {
  const note = (id: string) =>
    ({
      id,
      version: "0.22.0",
      title: `Step ${id}`,
      body: `Do ${id}`,
      snippet: "",
      docs: "",
      platforms: [],
    }) as UpgradeNote
  const onDone = vi.fn()
  show(
    <StepsCard notes={[note("a"), note("b")]} busy={false} onDone={onDone} />
  )
  expect(screen.getByText("Do a")).toBeTruthy()
  expect(screen.queryByText("Do b")).toBeNull()
  fireEvent.click(screen.getByRole("button", { name: "Step b: done" }))
  expect(onDone).toHaveBeenLastCalledWith(["b"])
  fireEvent.click(screen.getByRole("button", { name: "Mark all done" }))
  expect(onDone).toHaveBeenLastCalledWith("all")
})

it("lists the security problems of the running version with their fix", () => {
  const one = {
    id: "GHSA-aaaa-bbbb-cccc",
    cve: "",
    title: "A problem",
    severity: "high" as const,
    url: "https://github.com/danbyte-net/danbyte/security/advisories/GHSA-aaaa-bbbb-cccc",
    published_at: null,
    fixed_in: "0.22.0",
  }
  show(
    <SecurityCard
      version="0.21.1"
      advisories={[one, { ...one, id: "b", title: "Another", fixed_in: "" }]}
    />
  )
  expect(
    screen.getByText("Danbyte 0.21.1 has 2 known security problems.")
  ).toBeTruthy()
  expect(screen.getByRole("link", { name: "A problem" })).toBeTruthy()
  expect(screen.getByText("Fixed in 0.22.0")).toBeTruthy()
  expect(screen.getByText("No fix yet")).toBeTruthy()
})

it("does not say up to date while a problem is known", () => {
  status({
    newest: "",
    advisories: [
      {
        id: "a",
        cve: "",
        title: "A problem",
        severity: "low",
        url: "",
        published_at: null,
        fixed_in: "",
      },
    ],
  })
  expect(screen.queryByText("Up to date")).toBeNull()
})
