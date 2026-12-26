// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import type { PrefixRoleMini } from "@/lib/api"
import { PrefixRoleSelect } from "./prefix-role-select"

// The role field clears a role only when the site changes: a cached list that
// predates the role must not take it off the prefix on the next save.

const { listMock } = vi.hoisted(() => ({
  listMock: vi.fn<(path: string) => Promise<unknown>>(),
}))
vi.mock("@/lib/api-all", () => ({ apiAll: listMock }))

const IT = { id: "it", name: "IT", slug: "it", color: "" } as PrefixRoleMini
const LAB = { id: "lab", name: "Lab", slug: "lab", color: "" } as PrefixRoleMini

const onChange = vi.fn()
let qc: QueryClient

function field(siteId: string, value: PrefixRoleMini | null = LAB) {
  return (
    <QueryClientProvider client={qc}>
      <PrefixRoleSelect
        siteId={siteId}
        value={value?.id ?? null}
        current={value}
        onChange={onChange}
      />
    </QueryClientProvider>
  )
}

beforeEach(() => {
  onChange.mockReset()
  listMock.mockReset()
  listMock.mockResolvedValue({ results: [IT] })
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
})
afterEach(cleanup)

it("keeps and shows a role its list lacks", async () => {
  render(field("s1"))
  await waitFor(() => expect(qc.isFetching()).toBe(0))
  expect(screen.getByText("Lab")).toBeTruthy()
  expect(onChange).not.toHaveBeenCalled()
})

it("clears a role the new site can't carry", async () => {
  const view = render(field("s1"))
  await waitFor(() => expect(qc.isFetching()).toBe(0))
  view.rerender(field("s2"))
  await waitFor(() => expect(onChange).toHaveBeenCalledWith(null))
})

it("keeps a role the new site can carry", async () => {
  const view = render(field("s1", IT))
  await waitFor(() => expect(listMock).toHaveBeenCalledTimes(1))
  view.rerender(field("s2", IT))
  await waitFor(() => expect(listMock).toHaveBeenCalledTimes(2))
  await waitFor(() => expect(qc.isFetching()).toBe(0))
  expect(onChange).not.toHaveBeenCalled()
})

it("takes another prefix's site and role together", async () => {
  const view = render(field("s1", IT))
  await waitFor(() => expect(qc.isFetching()).toBe(0))
  view.rerender(field("s2", LAB))
  await waitFor(() => expect(listMock).toHaveBeenCalledTimes(2))
  await waitFor(() => expect(qc.isFetching()).toBe(0))
  expect(onChange).not.toHaveBeenCalled()
})
