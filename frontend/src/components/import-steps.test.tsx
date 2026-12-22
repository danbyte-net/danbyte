// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import {
  checkedText,
  ImportActions,
  ImportOutcome,
  useImport,
} from "@/components/import-steps"
import { workIn } from "@/lib/change-set"
import type { BackgroundRunDetail, ImportResult } from "@/lib/api"

const mocks = vi.hoisted(() => ({
  send: vi.fn(),
  run: vi.fn(),
  act: vi.fn(),
  success: vi.fn(),
}))
vi.mock("@/lib/api", async (original) => ({
  ...(await original<object>()),
  ioImport: mocks.send,
  backgroundRun: mocks.run,
  backgroundRunAction: mocks.act,
}))
vi.mock("sonner", () => ({
  toast: { success: mocks.success, error: vi.fn() },
}))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const checked = (over: Partial<ImportResult> = {}): ImportResult => ({
  total: 5000,
  created: 180,
  updated: 18,
  errors: [{ row: 7, error: "site: no site matching 'X'." }],
  dry_run: true,
  not_processed: 4800,
  continue_from: 201,
  ...over,
})

const run = (over: Partial<BackgroundRunDetail> = {}): BackgroundRunDetail => ({
  id: "r1",
  kind: "import",
  title: "Devices",
  object_type: "device",
  dry_run: false,
  checking: false,
  state: "running",
  waiting: "",
  total: 5000,
  done: 2300,
  counts: { created: 2296, failed: 4 },
  stopped_at: "",
  detail: "",
  cancelling: false,
  input_name: "f.csv",
  output_name: "",
  output_size: 0,
  started_by: "ann",
  mine: true,
  created_at: "2026-12-22T10:00:00Z",
  started_at: null,
  finished_at: null,
  files_until: null,
  can_download: false,
  can_download_failed: false,
  can_continue: false,
  issues: [],
  ...over,
})

const source = { format: "csv" as const, content: "name\na" }

function Harness({ onDone }: { onDone?: () => void }) {
  const job = useImport("device", onDone)
  return (
    <>
      <button onClick={() => job.check(source)}>pick</button>
      <ImportOutcome job={job} />
      <ImportActions job={job} />
    </>
  )
}

function start(onDone?: () => void) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <Harness onDone={onDone} />
    </QueryClientProvider>
  )
  fireEvent.click(screen.getByText("pick"))
}

it("says how much of the file was looked at", () => {
  expect(checkedText(checked())).toBe(
    "First 200 of 5,000 rows checked: 180 new, 18 to update, 1 with errors"
  )
  expect(
    checkedText(
      checked({
        total: 1,
        created: 1,
        updated: 0,
        errors: [],
        not_processed: 0,
        continue_from: null,
      })
    )
  ).toBe("1 row checked: 1 new")
})

it("checks the first rows, then hands a large file to a run", async () => {
  mocks.send.mockResolvedValueOnce(checked())
  start()
  await screen.findByText(/First 200 of 5,000/)
  expect(mocks.send).toHaveBeenCalledWith("device", source, {
    dry_run: true,
    limit: 200,
  })
  expect(screen.getByText("Check all rows")).toBeTruthy()

  mocks.send.mockResolvedValueOnce({ run: run() })
  mocks.run.mockResolvedValue(run())
  fireEvent.click(screen.getByText("Import"))
  await screen.findByText("2,300 of 5,000, 4 failed")
  expect(mocks.send).toHaveBeenLastCalledWith("device", source, {
    dry_run: false,
    background: true,
    start_row: undefined,
  })
  mocks.act.mockResolvedValue(run({ cancelling: true }))
  fireEvent.click(screen.getByText("Cancel"))
  await waitFor(() => expect(mocks.act).toHaveBeenCalledWith("r1", "cancel"))
})

it("is through at once with a small file", async () => {
  const small = {
    total: 2,
    created: 2,
    updated: 0,
    errors: [],
    not_processed: 0,
    continue_from: null,
  }
  mocks.send.mockResolvedValueOnce(checked(small))
  const done = vi.fn()
  start(done)
  await screen.findByText("2 rows checked: 2 new")
  expect(screen.queryByText("Check all rows")).toBeNull()
  mocks.send.mockResolvedValueOnce(checked({ ...small, dry_run: false }))
  fireEvent.click(screen.getByText("Import"))
  await waitFor(() => expect(done).toHaveBeenCalled())
  expect(mocks.success).toHaveBeenCalledWith("Imported: 2 created")
})

it("goes on from the row a direct import had to stop at", async () => {
  mocks.send.mockResolvedValueOnce(
    checked({ total: 200, not_processed: 0, continue_from: null })
  )
  start()
  await screen.findByText(/200 rows checked/)
  mocks.send.mockResolvedValueOnce(
    checked({
      total: 200,
      dry_run: false,
      errors: [],
      not_processed: 40,
      continue_from: 161,
    })
  )
  fireEvent.click(screen.getByText("Import"))
  await screen.findByText(/40 rows left, from row 161/)
  mocks.send.mockResolvedValueOnce(checked({ dry_run: false }))
  fireEvent.click(screen.getByText("Continue"))
  await waitFor(() =>
    expect(mocks.send).toHaveBeenLastCalledWith(
      "device",
      source,
      expect.objectContaining({ start_row: 161, dry_run: false })
    )
  )
})

it("names the row a run stopped at and offers its files", async () => {
  mocks.send.mockResolvedValueOnce(checked())
  start()
  await screen.findByText(/First 200/)
  const stopped = run({
    state: "failed",
    stopped_at: "Stopped at row 3,398",
    detail: "It broke off.",
    can_continue: true,
    can_download_failed: true,
  })
  mocks.send.mockResolvedValueOnce({ run: stopped })
  mocks.run.mockResolvedValue(stopped)
  fireEvent.click(screen.getByText("Import"))
  await screen.findByText("Stopped at row 3,398")
  expect(screen.getByText("Continue")).toBeTruthy()
  expect(
    screen.getByText("Failed rows").closest("a")?.getAttribute("href")
  ).toBe("/api/background-runs/r1/failed-rows/")
})

it("wants every row to be fine when asked", async () => {
  mocks.send.mockResolvedValueOnce(checked({ errors: [] }))
  start()
  await screen.findByText(/First 200/)
  fireEvent.click(screen.getByLabelText(/Only if every row is fine/))
  const looking = run({ checking: true, counts: { created: 2300 } })
  mocks.send.mockResolvedValueOnce({ run: looking })
  mocks.run.mockResolvedValue(looking)
  fireEvent.click(screen.getByText("Import"))
  await screen.findByText("Checking 2,300 of 5,000")
  expect(mocks.send).toHaveBeenLastCalledWith(
    "device",
    source,
    expect.objectContaining({ only_if_valid: true })
  )
})

it("does not send what it has seen an error in", async () => {
  mocks.send.mockResolvedValueOnce(checked())
  start()
  await screen.findByText(/First 200/)
  fireEvent.click(screen.getByLabelText(/Only if every row is fine/))
  expect(screen.getByText<HTMLButtonElement>("Import").disabled).toBe(true)
})

it("can't import while collecting into a change set", async () => {
  mocks.send.mockResolvedValueOnce(checked())
  start()
  await screen.findByText(/First 200 of 5,000/)
  workIn({ id: "c1", name: "Refresh" })
  try {
    for (const name of ["Check all rows", "Import"])
      await waitFor(() =>
        expect(
          screen.getByRole<HTMLButtonElement>("button", { name }).disabled
        ).toBe(true)
      )
  } finally {
    workIn(null)
  }
  await waitFor(() =>
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Import" }).disabled
    ).toBe(false)
  )
})
