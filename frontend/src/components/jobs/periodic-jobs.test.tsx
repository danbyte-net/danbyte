// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { TooltipProvider } from "@/components/ui/tooltip"
import { JobOffLine } from "@/components/jobs/job-off-line"
import { PeriodicJobsTable } from "@/components/jobs/periodic-jobs"
import { howLong, jobsOfPage } from "@/lib/periodic-jobs"
import type { PeriodicJob, PeriodicJobs } from "@/lib/periodic-jobs"

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({
    me: { is_superuser: true, prefs: {} },
    can: () => true,
    canDo: () => true,
  }),
}))

globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
}
window.scrollTo = vi.fn()

const job = (over: Partial<PeriodicJob>): PeriodicJob => ({
  name: "discover",
  title: "Discover addresses",
  does: "Scans the prefixes that have discovery on.",
  stops: "New addresses are no longer found.",
  every_seconds: 300,
  cadence: "every 5 minutes",
  on: true,
  off_by: "",
  off_by_user: "",
  off_at: null,
  fixed: "",
  may_switch: true,
  may_run: true,
  why_not_run: null,
  next_run: null,
  last_run: null,
  late: false,
  ...over,
})

function show(element: React.ReactNode) {
  const root = createRootRoute({ component: () => element })
  const at = (path: string) =>
    createRoute({ getParentRoute: () => root, path, component: () => null })
  const router = createRouter({
    routeTree: root.addChildren([at("/"), at("/jobs")]),
    history: createMemoryHistory({ initialEntries: ["/jobs"] }),
  })
  render(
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
const table = (jobs: PeriodicJob[], over: Partial<PeriodicJobs> = {}) =>
  show(
    <PeriodicJobsTable
      data={{
        scheduler_running: true,
        scheduler_last_run: null,
        bare_metal: true,
        jobs,
        ...over,
      }}
    />
  )
const saved = () =>
  apiMock.mock.calls.filter(([, init]) => init?.method === "PATCH")

beforeEach(() => apiMock.mockResolvedValue({}))
afterEach(() => {
  cleanup()
  apiMock.mockReset()
})

describe("the periodic jobs", () => {
  it("says what stops before it switches one off", async () => {
    table([job({})])
    fireEvent.click(await screen.findByRole("switch"))
    expect((await screen.findByRole("alertdialog")).textContent).toContain(
      "New addresses are no longer found."
    )
    expect(saved()).toHaveLength(0)
    fireEvent.click(screen.getByRole("button", { name: "Switch off" }))
    await waitFor(() =>
      expect(saved()).toEqual([
        [
          "/api/jobs/periodic/discover/",
          { method: "PATCH", body: '{"on":false}' },
        ],
      ])
    )
  })

  it("switches one on at once", async () => {
    table([job({ on: false, off_by: "user" })])
    fireEvent.click(await screen.findByRole("switch"))
    await waitFor(() => expect(saved()).toHaveLength(1))
  })

  it("does not offer what the server or the job itself decides", async () => {
    table([
      job({ on: false, off_by: "server", may_switch: false, may_run: false }),
      job({
        name: "prune",
        title: "Delete old data",
        fixed: "Always on: the disk fills up without it.",
        may_switch: false,
        may_run: false,
      }),
    ])
    expect(
      (await screen.findByRole<HTMLButtonElement>("switch")).disabled
    ).toBe(true)
    expect(
      screen
        .getByRole("link", { name: "Off on the server (.env)" })
        .getAttribute("href")
    ).toContain("switch-a-job-off")
    expect(screen.getByText("Always on")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "Run now" })).toBeNull()
  })

  it("says once that the scheduler is not running", async () => {
    table([job({})], { scheduler_running: false })
    expect((await screen.findByRole("alert")).textContent).toContain(
      "systemctl --user restart danbyte-scheduler"
    )
  })
})

describe("a scheduler that has stopped", () => {
  const ran = (minutes: number) =>
    new Date(Date.now() - minutes * 60_000).toISOString()
  const run = (minutes: number) => ({
    id: "1",
    status: "ok" as const,
    summary: "",
    detail: {},
    started_at: ran(minutes),
    finished_at: ran(minutes),
    duration_seconds: 1,
  })

  it("says how long, and no OK on a job that is late", async () => {
    table([job({ late: true, last_run: run(26) })], {
      scheduler_running: false,
      scheduler_last_run: ran(26),
    })
    expect((await screen.findByRole("alert")).textContent).toContain(
      "The scheduler hasn't run for 26 minutes."
    )
    expect(screen.getByText("Late")).toBeTruthy()
    expect(screen.queryByText("OK")).toBeNull()
  })

  it("lists a late job before the others", async () => {
    table([
      job({ name: "a", title: "A job", last_run: run(1) }),
      job({ name: "z", title: "Z job", late: true, last_run: run(60) }),
    ])
    const names = await screen.findAllByRole("button", { name: /^[AZ] job$/ })
    expect(names.map((b) => b.textContent)).toEqual(["Z job", "A job"])
  })

  it("says that Redis does not answer, and not that it stopped", async () => {
    table([job({})], { scheduler_running: null })
    expect((await screen.findByRole("status")).textContent).toContain(
      "Redis does not answer."
    )
    expect(screen.queryByRole("alert")).toBeNull()
  })

  it("counts as the notification does", () => {
    const now = Date.parse("2026-08-13T10:00:00Z")
    const ago = (m: number) =>
      howLong(new Date(now - m * 60_000).toISOString(), now)
    expect([0, 26, 119, 185, 3000].map(ago)).toEqual([
      "1 minute",
      "26 minutes",
      "119 minutes",
      "3 hours",
      "2 days",
    ])
  })
})

describe("a page that needs a job", () => {
  it("says what stops, for its own jobs only", async () => {
    apiMock.mockResolvedValue({
      jobs: [
        {
          name: "scripts",
          title: "Scheduled scripts",
          stops: "Scheduled scripts no longer start.",
          off_by: "server",
        },
        { name: "digest", title: "Summary email", stops: "x", off_by: "user" },
      ],
    })
    show(<JobOffLine pathname="/scripts" />)
    const line = await screen.findByRole("status")
    expect(line.textContent).toBe(
      "Scheduled scripts is off on the server. Scheduled scripts no longer start. Open the job"
    )
  })

  it("knows no jobs for other pages", () => {
    expect(jobsOfPage("/devices")).toEqual([])
    expect(jobsOfPage("/prefixes/1")).toEqual([])
    expect(jobsOfPage("/monitoring/checks")).toContain("dispatch")
    // The second mails the next person when nobody acknowledges.
    const oncall = ["oncall", "alert-maintenance"]
    expect(jobsOfPage("/monitoring/on-call")).toEqual(oncall)
    expect(jobsOfPage("/monitoring/on-call/t1")).toEqual(oncall)
  })
})
