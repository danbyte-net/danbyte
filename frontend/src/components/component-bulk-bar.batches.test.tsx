// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/api"
import { ComponentBulkBar } from "./component-bulk-bar"

// The component bulk calls take 1000 ids (#286). Delete and Edit hand a
// bigger selection to a background run (#578); rename and clone check names across the whole
// selection, so past 1000 they say so instead of running.

const { apiMock, toastMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  toastMock: { success: vi.fn(), error: vi.fn() },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("sonner", () => ({ toast: toastMock }))

afterEach(cleanup)
beforeEach(() => {
  apiMock.mockReset()
  toastMock.success.mockReset()
  toastMock.error.mockReset()
})

const rows = (n: number) =>
  Array.from({ length: n }, (_, i) => ({ id: `i${i}`, name: `eth${i}` }))

function mount(n: number) {
  const qc = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  })
  const onCleared = vi.fn()
  render(
    <QueryClientProvider client={qc}>
      <ComponentBulkBar
        endpoint="/api/interfaces/"
        kindLabel="interface"
        selected={rows(n)}
        onCleared={onCleared}
        invalidate={[["device-interfaces"]]}
        fields={[{ key: "description", label: "Description", kind: "text" }]}
      />
    </QueryClientProvider>
  )
  return onCleared
}

/** The bulk calls so far: endpoint and how many ids each carried. */
const bulkCalls = () =>
  apiMock.mock.calls
    .filter(([path]) => path.includes("/bulk-"))
    .map(([path, init]) => {
      const body = JSON.parse(String(init?.body)) as {
        ids: string[]
        fields?: Record<string, unknown>
      }
      return { path, n: body.ids.length, fields: body.fields }
    })
const sizes = () => bulkCalls().map((c) => c.n)

describe("ComponentBulkBar over more rows than one call takes", () => {
  const running = (over: object = {}) => ({
    id: "r1",
    state: "running",
    done: 1000,
    counts: { deleted: 1000 },
    issues: [],
    detail: "",
    ...over,
  })

  it("hands a delete to a background run", async () => {
    apiMock.mockImplementation((path) =>
      Promise.resolve(
        path.startsWith("/api/background-runs/")
          ? running({ state: "done", done: 1500, counts: { deleted: 1500 } })
          : { run: running({ state: "queued", done: 0 }) }
      )
    )
    const onCleared = mount(1500)
    fireEvent.click(screen.getByRole("button", { name: /Delete/ }))
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }))
    await vi.waitFor(() => expect(onCleared).toHaveBeenCalled(), 3000)
    expect(sizes()).toEqual([1500])
    expect(JSON.parse(String(apiMock.mock.calls[0][1]?.body))).toMatchObject({
      background: true,
    })
    expect(toastMock.success).toHaveBeenCalledWith("Deleted 1500")
  })

  it("says how far a run got that stopped", async () => {
    apiMock.mockImplementation((path) =>
      Promise.resolve(
        path.startsWith("/api/background-runs/")
          ? running({ state: "failed", detail: "Server error." })
          : { run: running() }
      )
    )
    const onCleared = mount(2500)
    fireEvent.click(screen.getByRole("button", { name: /Delete/ }))
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }))
    await vi.waitFor(
      () =>
        expect(toastMock.error).toHaveBeenCalledWith(
          "Deleted 1000 of 2500 interfaces.",
          { description: "Server error." }
        ),
      3000
    )
    expect(onCleared).not.toHaveBeenCalled()
  })

  it("goes on in calls of 1000 without a job queue, and keeps the dialog when one fails", async () => {
    let updates = 0
    apiMock.mockImplementation((path, init) => {
      // The dialog's own lookups (choices) answer empty.
      if (!path.endsWith("bulk-update/")) return Promise.resolve({})
      if (String(init?.body).includes('"background":true'))
        return Promise.reject(new ApiError(503, { detail: "No queue." }))
      updates += 1
      return updates === 1
        ? Promise.resolve({ updated: 1000 })
        : Promise.reject(new ApiError(500, { detail: "Server error." }))
    })
    const onCleared = mount(2500)
    fireEvent.click(screen.getByRole("button", { name: /Edit/ }))
    fireEvent.click(await screen.findByRole("checkbox"))
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "uplink" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Apply to 2500" }))
    await vi.waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith(
        "Updated 1000 of 2500 interfaces.",
        { description: "Server error." }
      )
    )
    expect(sizes()).toEqual([2500, 1000, 1000])
    expect(bulkCalls()[1].fields).toEqual({ description: "uplink" })
    // Applying again is harmless, so the fields stay for another go.
    expect(screen.getByRole("button", { name: "Apply to 2500" })).toBeTruthy()
    expect(onCleared).not.toHaveBeenCalled()
  })

  it("holds rename and clone back past 1000 rows", async () => {
    mount(1001)
    fireEvent.click(screen.getByRole("button", { name: /Rename/ }))
    fireEvent.change(await screen.findByPlaceholderText("text to find"), {
      target: { value: "eth" },
    })
    expect(screen.getByText("At most 1000 interfaces at a time.")).toBeTruthy()
    const rename = screen.getByRole("button", { name: "Rename 1001" })
    expect(rename.hasAttribute("disabled")).toBe(true)
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }))

    fireEvent.click(await screen.findByRole("button", { name: /Clone/ }))
    expect(
      await screen.findByText("At most 1000 interfaces at a time.")
    ).toBeTruthy()
    const clone = screen.getByRole("button", { name: "Clone 1001" })
    expect(clone.hasAttribute("disabled")).toBe(true)
    expect(apiMock).not.toHaveBeenCalled()
  })

  it("renames 1000 rows in one call", async () => {
    apiMock.mockResolvedValue({ renamed: 1000 })
    const onCleared = mount(1000)
    fireEvent.click(screen.getByRole("button", { name: /Rename/ }))
    fireEvent.change(await screen.findByPlaceholderText("text to find"), {
      target: { value: "eth" },
    })
    expect(screen.queryByText(/at a time/)).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Rename 1000" }))
    await vi.waitFor(() => expect(onCleared).toHaveBeenCalled())
    expect(apiMock.mock.calls[0][0]).toBe("/api/interfaces/bulk-rename/")
    expect(sizes()).toEqual([1000])
  })
})
