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

import { ApiError } from "@/lib/api"
import type * as Api from "@/lib/api"
import type { NotificationChannel } from "@/lib/api"
import { ChannelForm } from "./channel-form"

// The webhook URL and the PagerDuty routing key are write-only: the form
// never prefills them, says when one is stored, and only sends a typed value.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useNavigate: () => () => {},
  useRouterState: (opts: {
    select: (s: { location: { search: object } }) => unknown
  }) => opts.select({ location: { search: {} } }),
}))

vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { is_authenticated: true }, canDo: () => true }),
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
if (!("ResizeObserver" in globalThis)) {
  ;(globalThis as unknown as Record<string, unknown>).ResizeObserver =
    ResizeObserverStub
}

const channel = (over: Partial<NotificationChannel>): NotificationChannel => ({
  id: "c1",
  name: "Ops",
  kind: "slack",
  config: {},
  on_statuses: [],
  min_severity: "warning",
  enabled: true,
  self_subscribable: false,
  send_status_changes: false,
  status_change_mode: "batched",
  status_change_interval_minutes: 30,
  status_change_last_run: null,
  match_prefix: null,
  match_ip: null,
  match_device: null,
  bot_token_set: false,
  url_set: false,
  routing_key_set: false,
  auto_created: false,
  created_at: "",
  updated_at: "",
  ...over,
})

const renderForm = (ch?: NotificationChannel) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChannelForm channel={ch} onSaved={() => {}} onCancel={() => {}} />
    </QueryClientProvider>
  )

const sentBody = () => {
  const call = apiMock.mock.calls.find(([, init]) => init?.method)
  return JSON.parse(String(call?.[1]?.body)) as Record<string, unknown>
}

if (!("scrollIntoView" in Element.prototype))
  (Element.prototype as unknown as Record<string, unknown>).scrollIntoView =
    () => {}

beforeEach(() => {
  apiMock.mockReset()
  apiMock.mockResolvedValue({ id: "c1" })
})
afterEach(cleanup)

describe("ChannelForm credentials", () => {
  it("shows a stored webhook URL as stored and keeps it on save", async () => {
    renderForm(channel({ kind: "slack", url_set: true }))
    const input = screen.getByPlaceholderText("Stored - type to replace")
    expect(input).toHaveProperty("value", "")
    expect(input).toHaveProperty("type", "password")
    expect(input).toHaveProperty("required", false)
    fireEvent.click(screen.getByRole("button", { name: "Save channel" }))
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(sentBody().config).toEqual({})
  })

  it("sends a typed replacement", async () => {
    renderForm(channel({ kind: "slack", url_set: true }))
    fireEvent.change(screen.getByPlaceholderText("Stored - type to replace"), {
      target: { value: "https://hooks.example.com/new" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Save channel" }))
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(sentBody().config).toEqual({ url: "https://hooks.example.com/new" })
  })

  it("never prefills a PagerDuty routing key", () => {
    renderForm(channel({ kind: "pagerduty", routing_key_set: true }))
    const input = screen.getByPlaceholderText("Stored - type to replace")
    expect(input).toHaveProperty("value", "")
    expect(input).toHaveProperty("type", "password")
  })
})

const TEAM = { id: "t1", name: "Network", color: "#2563eb" }

describe("ChannelForm for PagerDuty (#245)", () => {
  const pagerduty = (over: Partial<NotificationChannel> = {}) =>
    channel({
      kind: "pagerduty",
      routing_key_set: true,
      config: { region: "eu" },
      ...over,
    })
  const save = async () => {
    fireEvent.click(screen.getByRole("button", { name: "Save channel" }))
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    return sentBody()
  }

  it("keeps the region and sends a new API key", async () => {
    renderForm(pagerduty({ oncall_teams: [TEAM] }))
    const box = screen.getByLabelText("API key")
    expect(box).toHaveProperty("type", "password")
    expect(box).toHaveProperty("required", false)
    fireEvent.change(box, { target: { value: " abc " } })
    const body = await save()
    expect(body.config).toEqual({ region: "eu", api_key: "abc" })
    expect(body.oncall_team_ids).toEqual(["t1"])
    expect(body.oncall_problems).toBe(true)
  })

  it("keeps a stored API key, and removes it when asked", async () => {
    renderForm(pagerduty({ api_key_set: true }))
    expect(screen.getByLabelText("API key")).toHaveProperty("value", "")
    expect((await save()).config).toEqual({ region: "eu" })
    apiMock.mockClear()
    fireEvent.click(screen.getByLabelText("Remove the stored API key"))
    expect((await save()).config).toEqual({ region: "eu", api_key: "" })
  })

  it("says why acknowledgements are not read", () => {
    renderForm(
      pagerduty({
        api_key_set: true,
        sync_error: "PagerDuty doesn't accept the API key.",
      })
    )
    expect(
      screen.getByText("PagerDuty doesn't accept the API key.")
    ).toBeTruthy()
  })
})

describe("ChannelForm on call (#245)", () => {
  it("needs no address when a team is on call", () => {
    renderForm(
      channel({
        kind: "email",
        config: { recipients: [] },
        oncall_teams: [TEAM],
      })
    )
    const box = screen.getByRole("textbox", { name: /Recipients/ })
    expect(box).toHaveProperty("required", false)
    fireEvent.click(screen.getByRole("button", { name: "Remove Network" }))
    expect(box).toHaveProperty("required", true)
  })

  it("starts as an email channel for the team it was opened from", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ChannelForm teamId="t1" onSaved={() => {}} onCancel={() => {}} />
      </QueryClientProvider>
    )
    fireEvent.change(screen.getByLabelText(/^Name/), {
      target: { value: "Network" },
    })
    fireEvent.click(screen.getByRole("button", { name: "Create channel" }))
    await waitFor(() =>
      expect(apiMock.mock.calls.some(([, init]) => init?.method)).toBe(true)
    )
    expect(sentBody()).toMatchObject({ kind: "email", oncall_team_ids: ["t1"] })
  })

  it("sends the teams and what it is only for", async () => {
    renderForm(
      channel({
        kind: "email",
        oncall_teams: [TEAM],
        sites: [{ id: "s1", name: "Aarhus" }],
        roles: [{ id: "r1", name: "Core", color: "#16a34a" }],
      })
    )
    // Shown before the lists have loaded, or when they can't be.
    screen.getByText("Aarhus")
    screen.getByText("Core")
    fireEvent.click(screen.getByRole("button", { name: "Save channel" }))
    await waitFor(() => expect(sentBody()).toBeTruthy())
    expect(sentBody()).toMatchObject({
      oncall_team_ids: ["t1"],
      site_ids: ["s1"],
      role_ids: ["r1"],
      tag_ids: [],
    })
  })

  it("offers no teams where nobody can be mentioned", () => {
    renderForm(channel({ kind: "slack", url_set: true }))
    expect(screen.queryByText("On-call teams")).toBeNull()
    screen.getByText("Device roles")
  })

  it("sends what else a Teams channel gets", async () => {
    renderForm(channel({ kind: "teams", url_set: true, oncall_teams: [TEAM] }))
    fireEvent.click(
      screen.getByRole("checkbox", { name: "When somebody else comes on call" })
    )
    fireEvent.click(screen.getByRole("button", { name: "Save channel" }))
    await waitFor(() => expect(sentBody()).toBeTruthy())
    expect(sentBody()).toMatchObject({
      oncall_team_ids: ["t1"],
      oncall_turns: true,
      oncall_problems: true,
    })
  })

  it("asks what else to send only with a team", () => {
    renderForm(channel({ kind: "teams", url_set: true }))
    screen.getByText("On-call teams")
    expect(screen.queryByText("Also send")).toBeNull()
  })

  it("shows what the server refused at the field, and keeps the form", async () => {
    apiMock.mockImplementation((_path, init) =>
      init?.method
        ? Promise.reject(
            new ApiError(400, { site_ids: ["Pick one of your sites."] })
          )
        : Promise.resolve({ results: [] })
    )
    renderForm(
      channel({
        kind: "email",
        oncall_teams: [TEAM],
        sites: [{ id: "s1", name: "Aarhus" }],
      })
    )
    fireEvent.click(screen.getByRole("button", { name: "Save channel" }))
    const said = await screen.findByText("Pick one of your sites.")
    expect(said.closest("[data-field-error]")?.textContent).toContain("Aarhus")
    screen.getByText("Network")
  })
})
