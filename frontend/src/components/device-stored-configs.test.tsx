// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { DeviceStoredConfigs } from "./device-stored-configs"

const { apiMock, canDoMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  canDoMock: vi.fn<(type: string, action: string) => boolean>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ canDo: canDoMock, me: {} }),
}))
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <DeviceStoredConfigs deviceId="d1" deviceName="sw1" />
    </QueryClientProvider>
  )
}

beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockResolvedValue({ results: [], count: 0 })
  canDoMock.mockReset()
})
afterEach(cleanup)

describe("stored configs on a device", () => {
  it("shows the empty state and Add config to an editor", async () => {
    canDoMock.mockReturnValue(true)
    renderIt()
    expect(await screen.findByText("No stored config yet.")).toBeTruthy()
    expect(screen.getByRole("button", { name: /Add config/ })).toBeTruthy()
    expect(apiMock).toHaveBeenCalledWith("/api/devices/d1/stored-configs/")
  })

  it("offers no Add config without change", async () => {
    canDoMock.mockImplementation((_, action) => action === "view_config")
    renderIt()
    expect(await screen.findByText("No stored config yet.")).toBeTruthy()
    expect(screen.queryByRole("button", { name: /Add config/ })).toBeNull()
  })

  it("stays out of the way without view config", () => {
    canDoMock.mockImplementation((_, action) => action === "change")
    const { container } = renderIt()
    expect(container.textContent).toBe("")
    expect(apiMock).not.toHaveBeenCalled()
  })
})
