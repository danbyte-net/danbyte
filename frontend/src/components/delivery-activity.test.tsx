// @vitest-environment jsdom
import type { ReactNode } from "react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import type { DeliveryActivity } from "@/lib/api"
import { DeliveryActivityList } from "@/components/delivery-activity"

const { api } = vi.hoisted(() => ({ api: vi.fn() }))
vi.mock("@/lib/api", () => ({ api }))
vi.mock("@/lib/datetime", () => ({
  useDateFormat: () => ({ formatDate: (v: string) => `<${v}>` }),
}))
vi.mock("@/components/cells/time-ago", () => ({ TimeCell: () => null }))
vi.mock("@/components/change-sets/outside-set", () => ({
  OutsideSet: ({ children }: { children: (blocked: boolean) => ReactNode }) =>
    children(false),
}))
vi.mock("@tanstack/react-router", () => ({
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}))
afterEach(cleanup)

const line = (over: Partial<DeliveryActivity>): DeliveryActivity => ({
  id: "1",
  kind: "sent",
  label: "Sent",
  at: "2026-12-22T10:00:00Z",
  by: null,
  text: "",
  comment: "",
  rows: [],
  hidden: 0,
  changes: [],
  told: [],
  failed: false,
  due: null,
  note: null,
  ...over,
})
const told = (name: string, mail_label: string) => ({
  person: null,
  name,
  address: "",
  bell: true,
  mail: "no_address" as const,
  mail_label,
})

const show = (results: DeliveryActivity[]) => {
  api.mockResolvedValue({ results })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <DeliveryActivityList id="d" />
    </QueryClientProvider>
  )
}

it("opens a line for everybody told, and only such a line", async () => {
  show([
    line({
      id: "2",
      kind: "told",
      label: "Told",
      text: "2 people told.",
      told: [
        told("Ria", "Email not sent: no address"),
        told("Bob", "Email sent"),
      ],
    }),
    line({ text: "1 device from A to B" }),
  ])
  fireEvent.click(await screen.findByText("1 device from A to B"))
  expect(screen.queryByText("Ria")).toBeNull()
  fireEvent.click(screen.getByText("2 people told."))
  expect(screen.getByText("Bell · Email not sent: no address")).toBeTruthy()
})

it("says what changed, with dates in the reader's way", async () => {
  show([
    line({
      kind: "changed",
      changes: [
        { field: "expected_on", label: "Expected", from: "", to: "2026-12-24" },
      ],
    }),
  ])
  await waitFor(() =>
    expect(screen.getByText(/empty → <2026-12-24>/)).toBeTruthy()
  )
})
