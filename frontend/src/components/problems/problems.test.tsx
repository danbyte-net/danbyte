// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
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

import { ApiError } from "@/lib/api"
import { fieldsFor, lookedAt, ruleMatchText } from "@/lib/problems"
import type {
  KnownProblem,
  MyReport,
  ProblemAccess,
  ProblemDetail,
  ProblemRule,
  ProblemsFor,
} from "@/lib/problems"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ProblemMarker } from "./badges"
import { MyReportsTab } from "./my-reports"
import {
  ProblemHeroBadge,
  ReportedProvider,
  useObjectProblems,
} from "./object-problems"
import { ProblemPage } from "./problem-page"
import { ProblemsPage } from "./problems-page"
import { ProblemRuleForm } from "./rule-form"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as Record<string, unknown>).ResizeObserver ??=
  ResizeObserverStub
if (!("scrollIntoView" in Element.prototype))
  (Element.prototype as unknown as Record<string, unknown>).scrollIntoView =
    () => {}

const { apiMock, denied } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
  denied: new Set<string>(),
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: (await import("@/lib/test-page-size")).stripPageSize(apiMock),
}))
vi.mock("@/lib/use-me", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  useMe: () => ({
    me: { username: "alice", perms: [], permissions: {}, datetime: null },
    canDo: (type: string, action: string) => !denied.has(`${type}.${action}`),
    humanIds: false,
  }),
}))

const ID = "11111111-1111-4111-8111-111111111111"
const TEAM = { id: "t1", name: "Servers", color: "#16a34a" }
const LATER = "2099-12-28T07:00:00Z"

const list = (results: unknown[]) => ({
  count: results.length,
  next: null,
  previous: null,
  results,
})
const about = (over: Partial<ProblemsFor> = {}): ProblemsFor => ({
  can_report: true,
  rule: { text: "Have you tried it again?", team: TEAM },
  looked_at: { me: LATER, several: LATER, everybody: "now" },
  problems: [],
  maintenance: [],
  known_down_since: null,
  ...over,
})
const known = (over: Partial<KnownProblem> = {}): KnownProblem => ({
  id: "p1",
  number: "P-12",
  since: "2026-12-27T08:12:00Z",
  state: "taken",
  team_name: "Servers",
  public_message: "Mail is back at 11:00.",
  reports: 3,
  mine: false,
  joined: false,
  ...over,
})
const rule = (over: Partial<ProblemRule> = {}): ProblemRule => ({
  id: "r1",
  name: "Servers",
  enabled: true,
  position: 1,
  team: TEAM,
  object_types: ["device"],
  sites: [],
  roles: [],
  device_types: [],
  manufacturers: [],
  tags: [],
  picks: [],
  text: "",
  night: "everybody",
  hours: {},
  visible: "",
  visible_groups: [],
  problem: "",
  ...over,
})
const detail = (over: Partial<ProblemDetail> = {}): ProblemDetail => ({
  id: "p1",
  number: "P-12",
  object: { object_type: "device", id: ID, name: "srv-mail-01" },
  rule: { id: "r1", name: "Servers" },
  team: TEAM,
  status: "new",
  affected: "everybody",
  reports: 1,
  created_at: "2026-12-27T08:12:00Z",
  taken_by: null,
  taken_at: null,
  solved_at: null,
  solved_text: "",
  public_message: "",
  looked_at: "now",
  change_sets: { sets: [], hidden: 0, make: false, link: false, ask: null },
  oncall: null,
  reported: [
    {
      id: "rep1",
      reporter: { id: null, name: "Bo Friis" },
      text: "Mail doesn't open.",
      affected: "everybody",
      since: null,
      created_at: "2026-12-27T08:12:00Z",
    },
  ],
  events: [
    {
      id: "e1",
      at: "2026-12-27T08:20:00Z",
      kind: "note",
      person: { id: null, name: "Ann Holm" },
      text: "Disk is full.",
      team_only: true,
    },
  ],
  facts: { address: "10.0.0.5", alerts: [] },
  parts: {},
  suspected: { parts: [], hidden: 0 },
  can: { take: true, solve: true, ask: true },
  ...over,
})
const report = (over: Partial<MyReport> = {}): MyReport => ({
  id: "rep1",
  problem_id: "p1",
  number: "P-12",
  object: { object_type: "device", id: ID, name: "srv-mail-01" },
  text: "Mail doesn't open.",
  affected: "me",
  created_at: "2026-12-27T08:12:00Z",
  status: "taken",
  team_name: "Servers",
  public_message: "",
  solved_at: null,
  solved_text: "",
  talk: [
    {
      id: "m1",
      at: "2026-12-27T08:30:00Z",
      from: "team",
      name: "Ann Holm",
      text: "On your phone too?",
    },
  ],
  waiting: true,
  can: { reply: true, works: true },
  ...over,
})

let answers: Record<string, unknown>
let sent: { path: string; method: string; body: Record<string, unknown> }[]
let access: ProblemAccess

beforeEach(() => {
  denied.clear()
  sent = []
  access = { problems: false, rules: false, settings: false, teams: [] }
  answers = {}
  apiMock.mockImplementation((path, init) => {
    if (init?.method && !path.endsWith("/preview/")) {
      sent.push({
        path,
        method: init.method,
        body: init.body ? JSON.parse(init.body as string) : {},
      })
      return Promise.resolve({ id: "new", number: "P-13", looked_at: "now" })
    }
    const key = Object.keys(answers).find((k) => path.startsWith(k))
    if (key) {
      const a = answers[key]
      return a instanceof Error ? Promise.reject(a) : Promise.resolve(a)
    }
    if (path === "/api/problems/access/") return Promise.resolve(access)
    if (path === "/api/me/prefs/")
      return Promise.resolve({ values: {}, defaults: {}, user_set: [] })
    if (path.startsWith("/api/timezones/"))
      return Promise.resolve({ timezones: ["UTC"] })
    return Promise.resolve(list([]))
  })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function show(ui: ReactNode, at = "/") {
  const root = createRootRoute()
  const page = (path: string) =>
    createRoute({ getParentRoute: () => root, path, component: () => ui })
  const router = createRouter({
    routeTree: root.addChildren([page("/"), page("/devices/$id"), page("/$")]),
    history: createMemoryHistory({ initialEntries: [at] }),
  })
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider router={router as never} />
      </TooltipProvider>
    </QueryClientProvider>
  )
  return router
}
const asked = (part: string) =>
  apiMock.mock.calls.filter(([path]) => path.includes(part))

/** The parts DetailShell places on the page of an object. */
function OnPage() {
  const p = useObjectProblems("srv-mail-01")
  return (
    <div data-testid="page">
      {p.button}
      <ReportedProvider reported={p.reported}>
        <ProblemHeroBadge />
      </ReportedProvider>
      {p.line}
      {p.dialog}
    </div>
  )
}
const onDevice = () => show(<OnPage />, `/devices/${ID}`)

describe("the page of an object", () => {
  it("shows nothing without a rule and without a problem", async () => {
    answers["/api/problems/for/"] = about({ can_report: false, rule: null })
    onDevice()
    await waitFor(() => expect(asked("/problems/for/")).toHaveLength(1))
    expect((await screen.findByTestId("page")).innerHTML).toBe("")
  })

  it("shows nothing when the answer is an error or something else", async () => {
    answers["/api/problems/for/"] = new ApiError(500, null)
    onDevice()
    await waitFor(() => expect(asked("/problems/for/")).toHaveLength(1))
    expect((await screen.findByTestId("page")).innerHTML).toBe("")
    cleanup()
    answers["/api/problems/for/"] = {}
    onDevice()
    await waitFor(() => expect(asked("/problems/for/")).toHaveLength(2))
    expect((await screen.findByTestId("page")).innerHTML).toBe("")
  })

  it("asks nothing on a page that can't have problems", async () => {
    show(<OnPage />, `/racks/${ID}`)
    await screen.findByTestId("page")
    expect(asked("/problems/")).toHaveLength(0)
  })

  it("sends a report: the text and one choice", async () => {
    answers["/api/problems/for/"] = about()
    onDevice()
    fireEvent.click(
      await screen.findByRole("button", { name: "Report a problem" })
    )
    const box = await screen.findByLabelText(/What is wrong/)
    expect(document.activeElement).toBe(box)
    expect(screen.getByText("Have you tried it again?")).toBeTruthy()
    // Nothing is sent, or lost, without the two answers.
    fireEvent.click(screen.getByRole("button", { name: "Send" }))
    expect(screen.getByText("Write what is wrong.")).toBeTruthy()
    expect(screen.getByText("Choose who is affected.")).toBeTruthy()
    expect(sent).toHaveLength(0)

    expect(screen.getByText(/looks at this from/)).toBeTruthy()
    fireEvent.change(box, { target: { value: " Mail doesn't open. " } })
    fireEvent.click(screen.getByRole("radio", { name: "Everybody" }))
    // At night, too, when everybody is affected.
    expect(screen.getByText("looks at this now")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Send" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toEqual({
      path: "/api/problems/reports/",
      method: "POST",
      body: {
        object_type: "device",
        object_id: ID,
        text: "Mail doesn't open.",
        affected: "everybody",
        other: false,
      },
    })
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
  })

  it("offers I have this too for a problem of somebody else", async () => {
    answers["/api/problems/for/"] = about({ problems: [known()] })
    onDevice()
    expect(await screen.findByText("Problem reported")).toBeTruthy()
    expect(screen.getByText(/Servers is working on it/)).toBeTruthy()
    expect(screen.getByText(/Mail is back at 11:00/)).toBeTruthy()
    expect(
      screen.queryByRole("button", { name: "Report a problem" })
    ).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "I have this too" }))
    // No text needed: they all have the same.
    fireEvent.click(await screen.findByRole("radio", { name: "Only me" }))
    fireEvent.click(screen.getByRole("button", { name: "Send" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toMatchObject({
      path: "/api/problems/p1/join/",
      body: { text: "", affected: "me" },
    })
  })

  it("lets the reporter report something else only", async () => {
    answers["/api/problems/for/"] = about({ problems: [known({ mine: true })] })
    onDevice()
    expect(await screen.findByText(/You reported this/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: "I have this too" })).toBeNull()
    fireEvent.click(
      screen.getByRole("button", { name: "Report something else" })
    )
    fireEvent.change(await screen.findByLabelText(/What is wrong/), {
      target: { value: "The fan is loud." },
    })
    fireEvent.click(screen.getByRole("radio", { name: "Only me" }))
    fireEvent.click(screen.getByRole("button", { name: "Send" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].body.other).toBe(true)
  })
})

describe("the badge in lists", () => {
  it("asks once for all rows", async () => {
    answers["/api/problems/open/"] = {
      ids: {
        b: { state: "reported", since: "2026-12-27T08:12:00Z", count: 1 },
      },
    }
    show(
      <ul>
        {["a", "b", "c"].map((id) => (
          <li key={id} data-testid={id}>
            <ProblemMarker kind="device" id={id} />
          </li>
        ))}
      </ul>
    )
    await within(await screen.findByTestId("b")).findByText("Problem reported")
    expect(screen.getByTestId("a").innerHTML).toBe("")
    expect(asked("/problems/open/")).toHaveLength(1)
  })
})

describe("my reports on the user's own page", () => {
  it("lists them, with the button for a new one", async () => {
    answers["/api/problems/mine/"] = list([report()])
    show(<MyReportsTab />, "/people/1?tab=reports&page=4")
    await screen.findAllByText("Servers")
    screen.getByRole("button", { name: "Report a problem" })
    // The page number of another tab isn't taken over.
    expect(asked("page=4")).toHaveLength(0)
  })
})

describe("report a problem from My reports", () => {
  it("offers it beside the own reports", async () => {
    answers["/api/problems/mine/"] = list([])
    show(<ProblemsPage />)
    fireEvent.click(
      await screen.findByRole("button", { name: "Report a problem" })
    )
    expect(await screen.findByText("What has a problem?")).toBeTruthy()
    const next = screen.getByRole("button", { name: "Next" })
    expect((next as HTMLButtonElement).disabled).toBe(true)
  })
})

describe("the Problems page", () => {
  it("is only the own reports for a normal user", async () => {
    denied.add("problemrule.add")
    answers["/api/problems/mine/"] = list([report()])
    show(<ProblemsPage />)
    expect(await screen.findByText("Message")).toBeTruthy()
    // What the team wrote is there without opening the row.
    expect(screen.getByText("On your phone too?")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Rules" })).toBeNull()
    expect(asked("/problems/rules/")).toHaveLength(0)
  })

  it("still has the own reports when the tabs can't be asked", async () => {
    denied.add("problemrule.view")
    answers["/api/problems/access/"] = new ApiError(403, null)
    show(<ProblemsPage />)
    expect(
      await screen.findByText("You haven't reported a problem yet.")
    ).toBeTruthy()
  })

  it("opens the report a mail names, and answers", async () => {
    answers["/api/problems/mine/"] = list([report()])
    show(<ProblemsPage />, "/?tab=mine&report=rep1")
    expect(await screen.findByText("On your phone too?")).toBeTruthy()
    const box = screen.getByLabelText("Write to Servers")
    fireEvent.change(box, { target: { value: "Yes" } })
    // A new line first, then it goes.
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true })
    expect(sent).toHaveLength(0)
    fireEvent.keyDown(box, { key: "Enter" })
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toMatchObject({
      path: "/api/problems/mine/rep1/reply/",
      body: { text: "Yes" },
    })
  })

  it("has the reader on the right and the team on the left", async () => {
    answers["/api/problems/mine/"] = list([report()])
    show(<ProblemsPage />, "/?tab=mine&report=rep1")
    const theirs = await screen.findByText("On your phone too?")
    expect(theirs.closest("li")?.dataset.mine).toBeUndefined()
    const lines = within(screen.getByRole("list", { name: "Messages" }))
    const own = lines.getByText("You").closest("li")
    expect(own?.dataset.mine).toBe("true")
  })

  it("starts with the open problems for a team", async () => {
    access = { problems: true, rules: true, settings: true, teams: [TEAM] }
    answers["/api/problems/?"] = list([
      { ...detail(), text: "Mail doesn't open." },
    ])
    show(<ProblemsPage />)
    expect(await screen.findByText("srv-mail-01")).toBeTruthy()
    expect(asked("page_size=25&status=open")).toHaveLength(1)
    // The number is on its tab.
    await screen.findByRole("button", { name: /^Problems ?1$/ })
    for (const tab of ["My reports", "Rules", "Not covered", "Settings"])
      expect(
        screen.getByRole("button", { name: new RegExp(`^${tab}`) })
      ).toBeTruthy()
  })
})

describe("a problem", () => {
  it("shows what is wrong and Take", async () => {
    answers["/api/problems/p1/"] = detail()
    show(<ProblemPage id="p1" />)
    expect(await screen.findByText("Mail doesn't open.")).toBeTruthy()
    expect(screen.getByText("Disk is full.")).toBeTruthy()
    expect(screen.getByText("Team only")).toBeTruthy()
    expect(
      screen.getByRole("link", { name: "Open device" }).getAttribute("href")
    ).toBe(`/devices/${ID}`)
    // Facts the reader may not see are not on the page.
    expect(screen.getByText("Open alerts")).toBeTruthy()
    expect(screen.queryByText("Changes in the last 7 days")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Take" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0].path).toBe("/api/problems/p1/take/")
  })

  it("has no buttons for a reader", async () => {
    answers["/api/problems/p1/"] = detail({ can: {} })
    show(<ProblemPage id="p1" />)
    await screen.findByText("Mail doesn't open.")
    for (const name of ["Take", "Solve", "Send", "More"])
      expect(screen.queryByRole("button", { name })).toBeNull()
  })

  it("writes to the reporter in the talk", async () => {
    answers["/api/problems/p1/"] = detail()
    show(<ProblemPage id="p1" />)
    const box = await screen.findByLabelText("Write to Bo Friis")
    fireEvent.change(box, { target: { value: "Since when?" } })
    fireEvent.click(screen.getByRole("button", { name: "Send" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toMatchObject({
      path: "/api/problems/p1/ask/",
      body: { text: "Since when?" },
    })
    // Kept until the server has it, then empty for the next one.
    await waitFor(() => expect((box as HTMLTextAreaElement).value).toBe(""))
  })

  it("says what a merged report was about", async () => {
    const d = detail()
    answers["/api/problems/p1/"] = detail({
      reported: [
        ...d.reported,
        {
          ...d.reported[0],
          id: "rep2",
          text: "The build server is full.",
          object: { object_type: "device", name: "build-01" },
        },
      ],
    })
    show(<ProblemPage id="p1" />)
    const line = (await screen.findByText("The build server is full.")).closest(
      "li"
    )
    expect(within(line as HTMLElement).getByText("build-01")).toBeTruthy()
    expect(screen.getAllByText("build-01")).toHaveLength(1)
  })

  it("solves with a line on what it was", async () => {
    answers["/api/problems/p1/"] = detail({ status: "taken" })
    show(<ProblemPage id="p1" />)
    fireEvent.click(await screen.findByRole("button", { name: "Solve" }))
    const dialog = await screen.findByRole("dialog")
    fireEvent.change(within(dialog).getByLabelText("What was it?"), {
      target: { value: "Disk full" },
    })
    fireEvent.click(within(dialog).getByRole("button", { name: "Solve" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toMatchObject({
      path: "/api/problems/p1/solve/",
      body: { text: "Disk full", as: "solved" },
    })
  })

  it("leads somebody who may not open it to their reports", async () => {
    answers["/api/problems/p1/"] = new ApiError(404, null)
    show(<ProblemPage id="p1" />)
    expect(await screen.findByText("You can't open this problem.")).toBeTruthy()
    expect(screen.getByRole("link", { name: "My reports" })).toBeTruthy()
  })
})

describe("a rule", () => {
  it("offers only the fields every chosen kind has", () => {
    expect(fieldsFor([])).toEqual([])
    expect(fieldsFor(["device"])).toContain("device_type_ids")
    expect(fieldsFor(["device", "virtualmachine"])).toEqual([
      "site_ids",
      "role_ids",
      "tag_ids",
    ])
    expect(fieldsFor(["application", "circuit"])).toEqual(["tag_ids"])
  })

  it("says what it is responsible for", () => {
    const pick = (name: string, exclude: boolean) => ({
      object_type: "device" as const,
      object_id: name,
      name,
      exclude,
    })
    expect(
      ruleMatchText(
        rule({
          object_types: ["device", "virtualmachine"],
          sites: [{ id: "s", name: "Aarhus" }],
          picks: [pick("fw-01", false), pick("lab-01", true)],
        })
      )
    ).toBe("Devices, Virtual machines · Aarhus and fw-01, except lab-01")
  })

  it("knows when the team looks at a report", () => {
    const a = { me: LATER, several: LATER, everybody: "now" }
    expect(lookedAt(a, null)).toBe(LATER)
    expect(lookedAt(a, "everybody")).toBe("now")
    expect(lookedAt("now", "me")).toBe("now")
  })

  it("previews and saves without a field that a kind doesn't have", async () => {
    answers["/api/problems/rules/preview/"] = {
      count: 42,
      by_type: { device: 40, virtualmachine: 2 },
      first: [{ object_type: "device", id: ID, name: "srv-mail-01" }],
      taken_by_earlier: 5,
    }
    show(
      <ProblemRuleForm
        rule={rule({
          manufacturers: [{ id: "m1", name: "Dell" }],
          hours: { "0": [["08:00", "16:00"]] },
        })}
        onSaved={() => undefined}
        onCancel={() => undefined}
      />
    )
    expect(await screen.findByText("42 objects")).toBeTruthy()
    expect(screen.getByText("5 of them go to an earlier rule.")).toBeTruthy()
    expect(screen.getByText("Manufacturers")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Virtual machines" }))
    expect(screen.queryByText("Manufacturers")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }))
    await waitFor(() => expect(sent).toHaveLength(1))
    expect(sent[0]).toMatchObject({
      path: "/api/problems/rules/r1/",
      method: "PATCH",
      body: {
        team_id: "t1",
        object_types: ["device", "virtualmachine"],
        manufacturer_ids: [],
        night: "everybody",
        hours: { "0": [["08:00", "16:00"]] },
      },
    })
  })
})
