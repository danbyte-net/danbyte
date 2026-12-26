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

import { TableIO } from "@/components/table-io"

const mocks = vi.hoisted(() => ({
  file: vi.fn(),
  download: vi.fn(),
  error: vi.fn(),
}))
vi.mock("@/lib/api", async (original) => ({
  ...(await original<object>()),
  api: () =>
    Promise.resolve({
      object_types: [
        {
          slug: "ipaddress",
          label: "IP address",
          group: "IPAM",
          natural_key: [],
          can_export: true,
          can_import: false,
        },
      ],
    }),
  ioExportFile: mocks.file,
}))
vi.mock("@/lib/table-export", async (original) => ({
  ...(await original<object>()),
  downloadBlob: mocks.download,
}))
vi.mock("@/lib/api-toast", async (original) => ({
  ...(await original<object>()),
  apiErrorToast: mocks.error,
}))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

async function exportCsv() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TableIO slug="ipaddress" exportFilter={{ prefix: "p1" }} />
    </QueryClientProvider>
  )
  fireEvent.keyDown(await screen.findByRole("button", { name: /Data/ }), {
    key: "Enter",
  })
  fireEvent.click(await screen.findByRole("menuitem", { name: "CSV (.csv)" }))
  await waitFor(() => expect(mocks.file).toHaveBeenCalled())
}

it("saves the export as a file", async () => {
  const blob = new Blob(["id"], { type: "text/csv" })
  mocks.file.mockResolvedValue({ blob, filename: "ipaddress.csv" })
  await exportCsv()
  expect(mocks.file).toHaveBeenCalledWith("ipaddress", {
    fmt: "csv",
    ids: undefined,
    filter: { prefix: "p1" },
  })
  await waitFor(() =>
    expect(mocks.download).toHaveBeenCalledWith(
      "ipaddress.csv",
      "text/csv",
      blob
    )
  )
})

it("shows why an export failed and saves nothing (#575)", async () => {
  const refused = new Error("too large")
  mocks.file.mockRejectedValue(refused)
  await exportCsv()
  await waitFor(() => expect(mocks.error).toHaveBeenCalledWith(refused))
  expect(mocks.download).not.toHaveBeenCalled()
})
