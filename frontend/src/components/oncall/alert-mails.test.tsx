// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { MonitoringAlert } from "@/lib/api"
import { defaultDateTimeSettings, formatTime } from "@/lib/datetime"
import type {
  OnCallDelivery,
  OnCallHistoryAlert,
  OnCallTeam,
} from "@/lib/oncall"
import { TooltipProvider } from "@/components/ui/tooltip"
import { OnCallHistory } from "./alert-history"
import { AlertMailsDialog, AlertProgress, TeamMails } from "./alert-mails"
import { MailProblem } from "./mail-problem"
import { SendTestButton } from "./send-test-button"

const { apiMock, denied, toast } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  denied: new Set<string>(),
  toast: { success: vi.fn(), error: vi.fn() },
}))
vi.mock("sonner", () => ({ toast }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { username: "alice", datetime: null },
    canDo: (type: string, action: string) => !denied.has(`${type}.${action}`),
    canManage: !denied.has("manage"),
  }),
}))
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const TEAM = { id: "t1", name: "Network", color: "#2563eb" }
const ALERT: OnCallHistoryAlert = {
  id: "a1",
  title: "HTTPS is down",
  severity: "critical",
  status: "firing",
  target: "10.0.0.7",
  state: "acknowledged",
  teams: [TEAM],
  opened_at: "2026-12-26T12:00:00Z",
  acknowledged_at: "2026-12-26T12:20:00Z",
  acknowledged_by: "Ben Keller",
  minutes_to_ack: 20,
  steps: 2,
  last_contact: { id: "ben", name: "Ben Keller" },
}
const mail = (over: Partial<OnCallDelivery>): OnCallDelivery => ({
  id: "d1",
  alert: ALERT,
  root_cause: null,
  team: TEAM,
  contact: { id: "ann", name: "Ann Holm" },
  address: "ann@example.org",
  step: 1,
  reason: "on_call",
  status: "sent",
  error: "",
  created_at: "2026-12-26T12:00:00Z",
  sent_at: "2026-12-26T12:00:05Z",
  ...over,
})
const MAILS = [
  mail({
    id: "d2",
    contact: { id: "ben", name: "Ben Keller" },
    address: "ben@example.org",
    step: 2,
    reason: "second",
    status: "sending",
    error: "The mail server is busy",
    sent_at: null,
  }),
  mail({ status: "failed", error: "Mailbox unknown" }),
]

let answers: Record<string, unknown>

beforeEach(() => {
  denied.clear()
  answers = {
    "/api/oncall/deliveries/": { count: 2, next: null, results: MAILS },
    "/api/oncall/alerts/": { count: 60, next: "x", results: [ALERT] },
  }
  apiMock.mockImplementation((path) =>
    Promise.resolve(answers[path.split("?")[0]])
  )
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function show(ui: ReactNode, at = "/") {
  const root = createRootRoute()
  const router = createRouter({
    routeTree: root.addChildren([
      createRoute({
        getParentRoute: () => root,
        path: "/",
        component: () => ui,
      }),
    ]),
    history: createMemoryHistory({ initialEntries: [at] }),
  })
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <RouterProvider router={router as never} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}
const asked = (path: string) =>
  apiMock.mock.calls.map(([p]) => p).filter((p) => p.startsWith(path))

describe("the alert history", () => {
  it("opens the mails of an alert under its row", async () => {
    show(<OnCallHistory teams={[TEAM]} />)
    const row = await screen.findByText("HTTPS is down")
    screen.getByText("after 20 min")
    expect(asked("/api/oncall/deliveries/")).toEqual([])
    fireEvent.click(row)
    await screen.findByText("Mailbox unknown")
    screen.getByText("Second")
    screen.getByText("Sending")
    screen.getByText("Failed")
    expect(asked("/api/oncall/deliveries/")[0]).toContain("alert=a1")
  })

  it("asks the server for a state, from the first page on", async () => {
    show(<OnCallHistory teams={[TEAM]} />, "/?page=2&team=t1")
    await screen.findByText("Page 2 of 3")
    fireEvent.click(screen.getByRole("button", { name: "Open" }))
    await waitFor(() =>
      expect(asked("/api/oncall/alerts/").at(-1)).toBe(
        "/api/oncall/alerts/?page=1&page_size=25&team=t1&state=open"
      )
    )
  })
})

describe("the mails of a team", () => {
  it("lists every kind, with a link to what it is about", async () => {
    const none = { alert: null, step: null }
    answers["/api/oncall/deliveries/"] = {
      count: 60,
      next: "x",
      results: [
        mail({ id: "m1", status: "failed", error: "Mailbox unknown" }),
        mail({
          ...none,
          id: "m2",
          reason: "root_cause",
          root_cause: { id: "rc1", name: "core-01" },
        }),
        mail({ ...none, id: "m3", reason: "handover" }),
        mail({ ...none, id: "m4", reason: "test" }),
      ],
    }
    show(<TeamMails teamId="t1" />, "/?mails_page=2")
    const link = await screen.findByRole("link", { name: "HTTPS is down" })
    expect(link.getAttribute("href")).toBe("/alerts?q=10.0.0.7&state=firing")
    expect(
      screen.getByRole("link", { name: "core-01" }).getAttribute("href")
    ).toBe("/root-causes/rc1")
    for (const text of ["Handover", "Test", "Failed", "Mailbox unknown"])
      screen.getByText(text)
    screen.getByText("Page 2 of 3")
    expect(asked("/api/oncall/deliveries/")).toEqual([
      "/api/oncall/deliveries/?team=t1&page=2&page_size=25",
    ])
  })
})

describe("an alert's on-call mails", () => {
  const next = new Date().toISOString()
  const alert = (oncall: MonitoringAlert["oncall"]) =>
    ({
      id: "a1",
      where: "10.0.0.7",
      kind: "icmp",
      template: null,
      acknowledged: true,
      acknowledged_at: "2026-12-26T12:20:00Z",
      acknowledged_by_name: "Ben Keller",
      oncall,
    }) as MonitoringAlert

  it("says who is next, and when", async () => {
    const onOpen = vi.fn()
    show(
      <AlertProgress
        alert={alert({
          state: "waiting",
          next_at: next,
          next_contact: { id: "c", name: "Carla Rossi" },
        })}
        onOpen={onOpen}
      />
    )
    const at = formatTime(next, defaultDateTimeSettings())
    const name = await screen.findByText("Carla Rossi")
    expect(name.closest("button")?.textContent).toContain(
      `Next: CRCarla Rossi at ${at}`
    )
    fireEvent.click(name)
    expect(onOpen).toHaveBeenCalled()
  })

  it("has no list to open without the right to see teams", async () => {
    denied.add("oncallteam.view")
    show(
      <AlertProgress
        alert={alert({ state: "stopped", next_at: null, next_contact: null })}
        onOpen={vi.fn()}
      />
    )
    await screen.findByText("Stopped")
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("lists them with who acknowledged", async () => {
    show(<AlertMailsDialog alert={alert(null)} onClose={vi.fn()} />)
    await screen.findByText(/^Acknowledged by Ben Keller, /)
    await screen.findByText("ann@example.org")
  })
})

describe("the line about mail", () => {
  const problem = (mail_problem: string) => {
    answers["/api/oncall/current/"] = { teams: [], mail_problem }
  }

  it("leads to the mail server", async () => {
    problem("no_server")
    show(<MailProblem />)
    const link = await screen.findByRole("link", { name: "Mail server" })
    expect(link.getAttribute("href")).toContain("/settings/email")
  })

  it("leads to the channels, for who may see them", async () => {
    problem("no_channel")
    const shown = show(<MailProblem />)
    const link = await screen.findByRole("link", { name: "Channels" })
    expect(link.getAttribute("href")).toBe("/alerts?tab=channels")
    shown.unmount()
    denied.add("notificationchannel.view")
    show(<MailProblem />)
    await screen.findByRole("status")
    expect(screen.queryByRole("link")).toBeNull()
  })

  it("is not there when mail works", async () => {
    problem("")
    show(
      <>
        <p>page</p>
        <MailProblem />
      </>
    )
    await screen.findByText("page")
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(screen.queryByRole("status")).toBeNull()
  })
})

describe("Send test", () => {
  const person = (id: string, name: string) => ({
    id,
    name,
    phone: "",
    email: `${id}@example.org`,
    user_id: null,
  })
  const team = (
    state: "on" | "gap" | "off_hours",
    outside_hours: OnCallTeam["outside_hours"] = "wait"
  ) => ({
    id: "t1",
    outside_hours,
    fallback: person("eve", "Eve Madsen"),
    now: {
      state,
      contact: state === "on" ? person("ann", "Ann Holm") : null,
      start: null,
      end: null,
      reason: null,
      next: null,
    },
  })
  const press = async (answer: unknown) => {
    answers["/api/oncall/teams/t1/test/"] = answer
    show(<SendTestButton team={team("on")} />)
    fireEvent.click(await screen.findByRole("button", { name: "Send test" }))
  }

  it("says who got it", async () => {
    await press({
      contact: { id: "ann", name: "Ann Holm" },
      address: "ann@example.org",
      status: "sent",
      error: "",
    })
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "Test sent to Ann Holm, ann@example.org"
      )
    )
  })

  it("says why nobody did", async () => {
    await press({
      contact: null,
      address: "",
      status: "skipped",
      error: "Outside the hours of the team.",
    })
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "Test not sent",
        expect.objectContaining({
          description: "Outside the hours of the team.",
        })
      )
    )
  })

  it.each([
    [team("on"), "To Ann Holm", false],
    [team("gap"), "To Eve Madsen, the fallback", false],
    [team("off_hours", "fallback"), "To Eve Madsen, the fallback", false],
    [team("off_hours"), "Off hours, nobody gets alerts now", true],
  ])("shows who gets it now (%#)", async (t, text, off) => {
    show(<SendTestButton team={t} />)
    const button = await screen.findByRole("button", { name: "Send test" })
    expect((button as HTMLButtonElement).disabled).toBe(off)
    fireEvent.focus(button.parentElement!)
    expect((await screen.findByRole("tooltip")).textContent).toBe(text)
  })
})
