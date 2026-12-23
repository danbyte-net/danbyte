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
import { jobsOfPage } from "@/lib/periodic-jobs"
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
      data={{ scheduler_running: true, bare_metal: true, jobs, ...over }}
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
  })
})
