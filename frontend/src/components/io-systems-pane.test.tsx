// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import { IoSystemsPane } from "./io-systems-pane"

// The I/O systems tab (#570): a header and a table per I/O system, the next
// free number suggested on Add, and no write buttons for a viewer.

const { apiMock, can } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  can: { current: true },
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", async (orig) => ({
  ...(await orig<object>()),
  useMe: () => ({ me: {}, canDo: () => can.current, humanIds: false }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => () => {},
  useRouterState: (opts: {
    select: (s: { location: { search: object } }) => unknown
  }) => opts.select({ location: { search: {} } }),
  Link: ({
    children,
    to,
    params,
  }: {
    children: React.ReactNode
    to: string
    params: { id: string }
  }) => <a href={to.replace("$id", params.id)}>{children}</a>,
}))
vi.mock("@/components/device-picker", () => ({
  DevicePicker: ({ onChange }: { onChange: (v: string) => void }) => (
    <button type="button" onClick={() => onChange("d9")}>
      Pick device
    </button>
  ),
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis))
  (globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub

const page = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
})
const SYSTEM = {
  id: "s1",
  numid: 1,
  name: "Line 2",
  controller: { id: "plc", name: "plc-1" } as object | null,
  controller_hidden: false,
  protocol: "profinet",
  protocol_display: "PROFINET",
  number: 100,
  site: { id: "site", name: "Plant 1" },
  device_count: 2,
  description: "",
  tags: [],
  custom_fields: {},
}
const row = (n: number, device: object | null) => ({
  id: `r${n}`,
  io_system: { id: "s1", name: "Line 2", protocol: "profinet" },
  device,
  device_number: n,
  device_name: `et200-${n}`,
  description: "",
})
const DEVICE = {
  id: "d1",
  name: "ET200-A",
  device_type: { id: "t1", name: "IM 155-6 PN" },
  station: { id: "st1", name: "Remote 1" },
  status: { id: "a", name: "Active", color: "#0a0", text_color: "#fff" },
  primary_ip: { id: "ip1", ip_address: "10.1.1.5", dns_name: "" },
}

function mount() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <IoSystemsPane scope={{ station: "st0" }} controllerId="plc" />
    </QueryClientProvider>
  )
}

let systems: unknown[]
beforeEach(() => {
  can.current = true
  systems = [SYSTEM]
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (init?.method === "POST")
      return Promise.resolve({ ...row(3, DEVICE), id: "new" })
    if (path.startsWith("/api/io-systems/"))
      return Promise.resolve(page(systems))
    if (path.startsWith("/api/io-devices/"))
      return Promise.resolve(page([row(1, DEVICE), row(2, null)]))
    return Promise.resolve(page([]))
  })
})
afterEach(cleanup)

describe("IoSystemsPane", () => {
  it("shows each system over its devices", async () => {
    mount()
    const name = await screen.findByText("ET200-A")
    expect(name.closest("a")?.getAttribute("href")).toBe("/devices/d1")
    expect(screen.getByText("PROFINET")).toBeTruthy()
    expect(screen.getByText("100")).toBeTruthy()
    expect(screen.getByText("Remote 1")).toBeTruthy()
    expect(screen.getByText("Active")).toBeTruthy()
    expect(screen.getByText("10.1.1.5")).toBeTruthy()
    expect(screen.getByText("Hidden")).toBeTruthy()
    expect(apiMock.mock.calls[0][0]).toContain("station=st0")
  })

  it("suggests the next free number, and again after Add another", async () => {
    mount()
    await screen.findByText("ET200-A")
    fireEvent.click(screen.getByText("Add I/O device"))
    const number = screen.getByLabelText<HTMLInputElement>("Device number")
    expect(number.value).toBe("3")
    fireEvent.click(screen.getByText("Pick device"))
    fireEvent.click(screen.getByText("Add another"))
    await waitFor(() => expect(number.value).toBe("4"))
    const post = apiMock.mock.calls.find((c) => c[1]?.method === "POST")!
    expect(JSON.parse(post[1]!.body as string)).toEqual({
      io_system_id: "s1",
      device_id: "d9",
      device_number: 3,
      device_name: "",
      description: "",
    })
  })

  it("offers a viewer nothing to change", async () => {
    can.current = false
    mount()
    await screen.findByText("ET200-A")
    for (const label of ["Add I/O system", "Add I/O device", "Edit", "Remove"])
      expect(screen.queryByText(label)).toBeNull()
  })

  it("saves once when submitted twice", async () => {
    mount()
    await screen.findByText("ET200-A")
    fireEvent.click(screen.getByText("Add I/O device"))
    fireEvent.click(screen.getByText("Pick device"))
    const form = screen.getByText("Add another").closest("form")!
    fireEvent.submit(form)
    fireEvent.submit(form)
    await waitFor(() => expect(screen.queryByText("Add another")).toBeNull())
    const posts = apiMock.mock.calls.filter((c) => c[1]?.method === "POST")
    expect(posts).toHaveLength(1)
  })

  it("asks for a controller only when there is none", async () => {
    systems = [{ ...SYSTEM, controller: null, controller_hidden: true }]
    mount()
    await screen.findByText("ET200-A")
    expect(screen.queryByText("Pick one")).toBeNull()
    fireEvent.click(screen.getAllByText("Edit")[0])
    expect(screen.getByLabelText("Controller").textContent).toContain("Hidden")
    expect(screen.queryByText("Pick device")).toBeNull()
    cleanup()
    systems = [{ ...SYSTEM, controller: null }]
    mount()
    expect(await screen.findByText("Pick one")).toBeTruthy()
  })

  it("says when there are none", async () => {
    systems = []
    mount()
    await screen.findByText("No I/O systems yet.")
    expect(screen.getByText("Add I/O system")).toBeTruthy()
  })
})
