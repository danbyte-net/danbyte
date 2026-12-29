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
  OnCallReach,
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
    canManageDeployment: !denied.has("manage"),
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
    screen.getByText("Next in line")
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
  const teams = [{ id: "ot", name: "Plant", color: "" }]
  const problem = (code: string, about: typeof teams = []) => {
    answers["/api/oncall/current/"] = {
      teams: [],
      mail_problems: code ? [{ code, teams: about }] : [],
    }
  }

  it.each(["no_server", "server_failing"])(
    "%s: to the server",
    async (code) => {
      problem(code)
      show(<MailProblem />)
      const link = await screen.findByRole("link", { name: "Mail server" })
      expect(link.getAttribute("href")).toContain("/settings/email")
    }
  )

  it("names the teams, and leads to the channels for who may see them", async () => {
    problem("no_channel", teams)
    const shown = show(<MailProblem />)
    const link = await screen.findByRole("link", { name: "Channels" })
    expect(link.getAttribute("href")).toBe("/alerts?tab=channels")
    screen.getByRole("link", { name: "Plant" })
    shown.unmount()
    denied.add("notificationchannel.view")
    show(<MailProblem />)
    await screen.findByRole("status")
    expect(screen.queryByRole("link", { name: "Channels" })).toBeNull()
  })

  it("leads to the address of Danbyte", async () => {
    problem("no_address")
    show(<MailProblem />)
    const link = await screen.findByRole("link", { name: "Address of Danbyte" })
    expect(link.getAttribute("href")).toContain("/settings/network")
  })

  it("is on the page of its own team only", async () => {
    problem("no_fallback", teams)
    const shown = show(<MailProblem team="ot" />)
    await screen.findByText("The fallback of this team can't be reached.")
    shown.unmount()
    show(<MailProblem team="net" />)
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(screen.queryByRole("status")).toBeNull()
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
  const person = (over: Partial<OnCallReach>): OnCallReach => ({
    id: "ann",
    name: "Ann Holm",
    phone: "",
    email: "ann@example.org",
    user_id: null,
    role: "",
    reasons: [],
    ...over,
  })
  const path = "/api/oncall/teams/t1/test/"
  const open = async (people: OnCallReach[], answer?: unknown) => {
    apiMock.mockImplementation((_, init) =>
      Promise.resolve(init?.method === "POST" ? answer : { people })
    )
    show(<SendTestButton team={TEAM} />)
    fireEvent.click(await screen.findByRole("button", { name: "Send test" }))
    return screen.findByRole<HTMLButtonElement>("button", { name: "Send" })
  }

  it("starts with who gets the alerts now, and says who got it", async () => {
    const send = await open(
      [person({ id: "bo", name: "Bo Lund" }), person({ role: "first" })],
      {
        contact: { id: "ann", name: "Ann Holm" },
        address: "ann@example.org",
        status: "sent",
        error: "",
      }
    )
    screen.getByText("Ann Holm gets the alerts now")
    fireEvent.click(send)
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        "Test sent to Ann Holm, ann@example.org"
      )
    )
    const [url, init] = apiMock.mock.calls.find((c) => c[1]?.method) ?? []
    expect(url).toBe(path)
    expect(JSON.parse(String(init?.body))).toEqual({ contact_id: "ann" })
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
  })

  it("stays open and says what the mail server said", async () => {
    const send = await open([person({ role: "first" })], {
      contact: { id: "ann", name: "Ann Holm" },
      address: "ann@example.org",
      status: "failed",
      error: "No such user.",
    })
    fireEvent.click(send)
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "Test not sent to Ann Holm, ann@example.org",
        expect.objectContaining({ description: "No such user." })
      )
    )
    screen.getByRole("dialog")
  })

  it("says what to fix, and what is only for information", async () => {
    const send = await open([
      person({
        role: "fallback",
        reasons: [
          { code: "no_email", blocks: true, until: null },
          { code: "not_now", blocks: false, until: null },
        ],
      }),
    ])
    expect(send.disabled).toBe(true)
    screen.getByText("Alerts don't reach Ann Holm")
    const rows = screen.getAllByRole("listitem").map((r) => r.textContent)
    expect(rows).toEqual([
      "Fix thisThe contact has no email address.Open contact",
      "InfoNot on call now. The fallback: gets an alert that nobody acknowledged.",
    ])
  })

  it("can test a team that is on no channel yet", async () => {
    const send = await open([
      person({
        role: "first",
        reasons: [{ code: "no_channel", blocks: true, until: null }],
      }),
    ])
    expect(send.disabled).toBe(false)
    expect(
      screen.getByRole("link", { name: "Add channel" }).getAttribute("href")
    ).toBe("/channels/new?team=t1")
  })

  it("has a way out of each reason for who may go there only", async () => {
    denied.add("contact.view")
    denied.add("notificationchannel.add")
    await open([
      person({
        role: "first",
        reasons: [
          { code: "no_channel", blocks: true, until: null },
          { code: "no_email", blocks: true, until: null },
          { code: "no_server", blocks: true, until: null },
        ],
      }),
    ])
    const links = screen.getAllByRole("link").map((l) => l.textContent)
    expect(links).toEqual(["Mail server"])
  })
})
