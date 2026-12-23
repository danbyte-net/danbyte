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

import { MonitoringSettingsForm } from "./settings-form"
import type { MonitoringSettings } from "@/lib/api"
import { TooltipProvider } from "@/components/ui/tooltip"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
}))
// The ARP-source picker stands in for its multi-pick hand-over: one button
// that ticks an already-listed device and two new ones.
vi.mock("@/components/device-picker", () => ({
  DevicePicker: (props: {
    onPickMany?: (items: { id: string; label: string }[]) => void
  }) => (
    <button
      type="button"
      onClick={() =>
        props.onPickMany?.([
          { id: "d0", label: "fw-0" },
          { id: "d1", label: "fw-1" },
          { id: "d2", label: "fw-2" },
        ])
      }
    >
      tick ARP sources
    </button>
  ),
}))
vi.mock("sonner", () => ({
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}))

// Radix measures checkboxes with ResizeObserver, which jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  ;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub
}

const SETTINGS: MonitoringSettings = {
  snmp_import_not_present: false,
  snmp_update_only: false,
  snmp_skip_unrouted_vlans: true,
  snmp_mac_from_fdb: false,
  snmp_default_vrf: null,
  arp_source_devices: [],
  arp_source_devices_detail: [],
  mac_port_display_limit: 4,
  mac_uplink_threshold: 4,
  mac_uplink_lldp: true,
  mac_retention_days: 30,
  snmp_poll_interval_minutes: 0,
  global_enabled: true,
  default_interval_seconds: 300,
  stale_after_scans: 0,
  stale_after_days: 0,
  skip_ip_statuses: [],
  skip_ip_status_detail: [],
  dns_sync_enabled: false,
  dns_resolvers: [],
  dns_clear_on_missing: false,
  dns_preserve_if_alive: true,
  renotify_enabled: false,
  renotify_interval_minutes: 60,
  escalate_enabled: false,
  escalate_after_minutes: 60,
  flap_threshold: 5,
  flap_window_minutes: 30,
  availability_frame: "30d",
  auto_clear_flapping: false,
  auto_clear_flapping_after_minutes: 60,
  fast_lane_max_checks: 0,
  group_notifications: false,
  group_threshold: 10,
  root_cause_enabled: true,
  root_cause_hold_seconds: 60,
  root_cause_hold_mode: "smart",
  discovery_enabled: false,
  discovery_min_prefix_length: 22,
  discovery_interval_minutes: 30,
  discovery_all_prefixes: false,
  cleanup_enabled: false,
  cleanup_after_days: 30,
  engine_offline_after_minutes: 0,
  flap_exclude_ip_statuses: [],
  flap_exclude_ip_status_detail: [],
  default_engine: null,
  outpost_repo_url: "",
  outpost_repo_token_set: false,
  updated_at: "2026-10-03T10:00:00Z",
}

afterEach(cleanup)
beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockImplementation((path, init) => {
    if (path === "/api/monitoring/settings/")
      return Promise.resolve(
        init?.method === "PATCH"
          ? { ...SETTINGS, ...JSON.parse(String(init.body)) }
          : SETTINGS
      )
    return Promise.resolve({ count: 0, results: [] })
  })
})

/** The number input under a NumberField's label. */
function numberField(label: string): HTMLInputElement {
  const input = screen
    .getByText(label)
    .closest("div.space-y-1")
    ?.querySelector("input")
  if (!input) throw new Error(`no input for ${label}`)
  return input
}

describe("MonitoringSettingsForm - MAC tracking", () => {
  it("loads the four settings and saves them back", async () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MonitoringSettingsForm />
      </QueryClientProvider>
    )
    expect(await screen.findByText("MAC tracking")).toBeTruthy()
    expect(numberField("MAC addresses shown per port").value).toBe("4")
    expect(numberField("Uplink if more than").value).toBe("4")
    expect(numberField("Delete MACs not seen for").value).toBe("30")

    fireEvent.change(numberField("MAC addresses shown per port"), {
      target: { value: "0" },
    })
    fireEvent.change(numberField("Uplink if more than"), {
      target: { value: "8" },
    })
    fireEvent.change(numberField("Delete MACs not seen for"), {
      target: { value: "14" },
    })
    fireEvent.click(
      screen.getByRole("checkbox", {
        name: /Ports with a switch as LLDP neighbour are uplinks/,
      })
    )
    fireEvent.click(
      screen.getByRole("button", { name: "Save monitoring settings" })
    )

    await vi.waitFor(() =>
      expect(
        apiMock.mock.calls.some(([, init]) => init?.method === "PATCH")
      ).toBe(true)
    )
    const [, init] = apiMock.mock.calls.find(([, i]) => i?.method === "PATCH")!
    expect(JSON.parse(String(init?.body))).toMatchObject({
      mac_port_display_limit: 0,
      mac_uplink_threshold: 8,
      mac_uplink_lldp: false,
      mac_retention_days: 14,
    })
  })
})

describe("MonitoringSettingsForm - ARP sources", () => {
  it("adds every ticked device once and saves the list", async () => {
    apiMock.mockImplementation(async (path, init) => {
      if (path === "/api/monitoring/settings/" && !init?.method)
        return {
          ...SETTINGS,
          arp_source_devices: ["d0"],
          arp_source_devices_detail: [{ id: "d0", name: "fw-0" }],
        }
      if (init?.method === "PATCH") return JSON.parse(String(init.body))
      return { results: [] }
    })
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MonitoringSettingsForm />
      </QueryClientProvider>
    )
    fireEvent.click(
      await screen.findByRole("button", { name: "tick ARP sources" })
    )
    // Chips for the new picks, and no second chip for the one already there.
    expect(screen.getAllByText("fw-0")).toHaveLength(1)
    expect(screen.getByText("fw-1")).toBeTruthy()
    expect(screen.getByText("fw-2")).toBeTruthy()
    fireEvent.click(
      screen.getByRole("button", { name: "Save monitoring settings" })
    )
    await vi.waitFor(() =>
      expect(
        apiMock.mock.calls.some(([, init]) => init?.method === "PATCH")
      ).toBe(true)
    )
    const [, init] = apiMock.mock.calls.find(([, i]) => i?.method === "PATCH")!
    expect(JSON.parse(String(init?.body))).toMatchObject({
      arp_source_devices: ["d0", "d1", "d2"],
    })
  })
})

describe("MonitoringSettingsForm - Poll devices every", () => {
  it("shows the stored interval and saves it back", async () => {
    apiMock.mockImplementation(async (path, init) => {
      if (path === "/api/monitoring/settings/" && !init?.method)
        return { ...SETTINGS, snmp_poll_interval_minutes: 30 }
      if (init?.method === "PATCH") return JSON.parse(String(init.body))
      return { results: [] }
    })
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MonitoringSettingsForm />
      </QueryClientProvider>
    )
    const label = await screen.findByText("Poll devices every")
    const field = label.closest("div.grid")
    expect(field?.querySelector("[role=combobox]")?.textContent).toContain(
      "30 minutes"
    )
    fireEvent.click(
      screen.getByRole("button", { name: "Save monitoring settings" })
    )
    await vi.waitFor(() =>
      expect(
        apiMock.mock.calls.some(([, init]) => init?.method === "PATCH")
      ).toBe(true)
    )
    const [, init] = apiMock.mock.calls.find(([, i]) => i?.method === "PATCH")!
    expect(JSON.parse(String(init?.body))).toMatchObject({
      snmp_poll_interval_minutes: 30,
    })
  })
})

describe("MonitoringSettingsForm - Nameservers", () => {
  it("keeps a typed comma and saves every address", async () => {
    apiMock.mockImplementation(async (path, init) => {
      if (path === "/api/monitoring/settings/" && !init?.method)
        return {
          ...SETTINGS,
          dns_sync_enabled: true,
          dns_resolvers: ["10.0.0.45"],
        }
      if (init?.method === "PATCH") return JSON.parse(String(init.body))
      return { results: [] }
    })
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MonitoringSettingsForm />
      </QueryClientProvider>
    )
    const input = (await screen.findByLabelText(
      "Nameservers"
    )) as HTMLInputElement
    expect(input.value).toBe("10.0.0.45")
    // The comma stays while the next address is still to come.
    fireEvent.change(input, { target: { value: "10.0.0.45," } })
    expect(input.value).toBe("10.0.0.45,")
    fireEvent.change(input, { target: { value: "10.0.0.45, 10.0.0.46" } })
    expect(input.value).toBe("10.0.0.45, 10.0.0.46")
    fireEvent.click(
      screen.getByRole("button", { name: "Save monitoring settings" })
    )
    await vi.waitFor(() =>
      expect(
        apiMock.mock.calls.some(([, init]) => init?.method === "PATCH")
      ).toBe(true)
    )
    const [, init] = apiMock.mock.calls.find(([, i]) => i?.method === "PATCH")!
    expect(JSON.parse(String(init?.body))).toMatchObject({
      dns_resolvers: ["10.0.0.45", "10.0.0.46"],
    })
  })
})

describe("MonitoringSettingsForm - accessible names (#461)", () => {
  it("names every input and select by its visible label", async () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <MonitoringSettingsForm />
      </QueryClientProvider>
    )
    expect(await screen.findByText("MAC tracking")).toBeTruthy()
    // The fields axe flagged: NumberFields and a CadenceSelect.
    expect(
      screen.getByRole("spinbutton", { name: "Stale after failed checks" })
    ).toBeTruthy()
    expect(
      screen.getByRole("spinbutton", { name: "MAC addresses shown per port" })
    ).toBeTruthy()
    expect(
      screen.getByRole("combobox", { name: /^Default check interval/ })
    ).toBeTruthy()
    // And nothing on the form is left without a name.
    for (const role of [
      "button",
      "combobox",
      "spinbutton",
      "textbox",
      "checkbox",
      "switch",
    ]) {
      expect(
        screen.queryAllByRole(role, { name: "" }).map((el) => el.outerHTML)
      ).toEqual([])
    }
  })
})

describe("MonitoringSettingsForm - discovery", () => {
  // #451: host discovery's settings live here, beside the address sweep,
  // and nowhere else.
  it("holds host discovery's controls next to address discovery", async () => {
    apiMock.mockImplementation((path) => {
      if (path === "/api/monitoring/settings/") return Promise.resolve(SETTINGS)
      if (path === "/api/discovery/status/")
        return Promise.resolve({
          deployment_enabled: true,
          deployment: {
            enabled: true,
            source: "setting",
            changed_by: "",
            changed_at: null,
            can_change: true,
          },
          enabled: true,
          active: true,
          can_manage: true,
          first_use_keys_allowed: true,
        })
      if (path === "/api/discovery/settings/")
        return Promise.resolve({
          deny_subnets: [],
          transports: { ssh_key: true, ssh_password: true, winrm: false },
          winrm: { available: true, label: "", reason: "" },
          nmap: {
            available: true,
            enabled: false,
            path: "/usr/bin/nmap",
            version: "7.98",
            label: "nmap 7.98 at /usr/bin/nmap",
            reason: "",
          },
          can_change: true,
          updated_at: "2026-11-11T00:00:00Z",
        })
      return Promise.resolve({ count: 0, results: [] })
    })
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MonitoringSettingsForm />
        </TooltipProvider>
      </QueryClientProvider>
    )
    expect(await screen.findByText("Address discovery")).toBeTruthy()
    expect(screen.getByText("Host discovery")).toBeTruthy()
    await waitFor(() =>
      expect(screen.getByRole("switch", { name: "SSH key login" })).toBeTruthy()
    )
    const names = screen
      .getAllByRole("switch")
      .map((s) => s.getAttribute("aria-label"))
    for (const n of [
      "All tenants",
      "SSH key login",
      "SSH password login",
      "WinRM over HTTPS",
      "nmap",
    ])
      expect(names).toContain(n)
    expect(
      screen.getByRole("textbox", { name: "Never scan these prefixes" })
    ).toBeTruthy()
  })
})

describe("MonitoringSettingsForm - root cause", () => {
  // #450: the switch, the hold and when it applies, saved together.
  it("saves the switch, hold seconds and hold mode", async () => {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MonitoringSettingsForm />
        </TooltipProvider>
      </QueryClientProvider>
    )
    const box = await screen.findByRole("checkbox", {
      name: "Find the root cause",
    })
    expect(box.getAttribute("data-state")).toBe("checked")
    const hold = screen.getByRole("spinbutton", { name: "Hold alerts for" })
    fireEvent.change(hold, { target: { value: "90" } })
    expect(screen.getByRole("combobox", { name: /^Hold when/ })).toBeTruthy()
    fireEvent.click(
      screen.getByRole("button", { name: "Save monitoring settings" })
    )
    await waitFor(() =>
      expect(
        apiMock.mock.calls.some(([, init]) => init?.method === "PATCH")
      ).toBe(true)
    )
    const [, init] = apiMock.mock.calls.find(([, i]) => i?.method === "PATCH")!
    expect(JSON.parse(String(init?.body))).toMatchObject({
      root_cause_enabled: true,
      root_cause_hold_seconds: 90,
      root_cause_hold_mode: "smart",
    })
    // Off hides the hold.
    fireEvent.click(box)
    expect(
      screen.queryByRole("spinbutton", { name: "Hold alerts for" })
    ).toBeNull()
  })
})
