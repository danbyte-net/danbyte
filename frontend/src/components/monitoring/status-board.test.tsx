// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import { StatusBoard } from "@/components/monitoring/status-board"
import type { DrawnBoard } from "@/components/monitoring/status-board"
import {
  fineText,
  ProblemSection,
} from "@/components/monitoring/address-problems"

const { go } = vi.hoisted(() => ({ go: vi.fn() }))
vi.mock("@tanstack/react-router", async (real) => ({
  ...(await real<object>()),
  useNavigate: () => go,
  Link: ({ children }: { children: React.ReactNode }) => <a>{children}</a>,
}))
afterEach(cleanup)

const none = {
  problems: [],
  problem_count: 0,
  checked: 2,
  up: 2,
  total: 2,
  fine_since: null,
  counts: {},
}
const small: DrawnBoard = {
  ...none,
  kind: "addresses",
  network: "10.0.4.0/24",
  size: 256,
  cells: [
    [17, "a", "down", "nas", "2026-12-23T10:00:00Z", ["down", "degraded"]],
    [20, "b", "up", "", null, ["up"]],
    [30, "c", "not_monitored", "", null, ["not_monitored"]],
  ],
}
const onAddress = vi.fn()
const onBlock = vi.fn()
const show = (board: DrawnBoard, props = {}) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StatusBoard
        board={board}
        onAddress={onAddress}
        onBlock={onBlock}
        {...props}
      />
    </QueryClientProvider>
  )
const square = (name: RegExp) => screen.getByRole("button", { name })

it("has a square per address, in its place, and says what it is", () => {
  show(small)
  const all = screen.getAllByRole("button")
  expect(all).toHaveLength(256)
  expect(all[17].getAttribute("aria-label")).toBe("10.0.4.17, down")
  expect(all[18].getAttribute("aria-label")).toBe("10.0.4.18, free")
  expect(all[30].getAttribute("aria-label")).toBe("10.0.4.30, not monitored")
  fireEvent.click(all[17])
  fireEvent.click(all[18])
  expect(onAddress.mock.calls).toEqual([["a"]])
})

it("dims what the filter leaves out, and marks the row's square", () => {
  show(small, { state: "degraded", hot: "b" })
  expect(square(/\.17,/).className).not.toContain("opacity-20")
  expect(square(/\.20,/).className).toContain("opacity-20")
  expect(square(/\.20,/).className).toContain("ring-foreground")
})

it("goes along with the arrow keys", () => {
  show(small)
  const all = screen.getAllByRole("button")
  all[0].focus()
  fireEvent.keyDown(all[0], { key: "ArrowDown" })
  expect(document.activeElement).toBe(all[16])
  fireEvent.keyDown(all[16], { key: "ArrowRight" })
  expect(document.activeElement).toBe(all[17])
  fireEvent.keyDown(all[17], { key: "ArrowUp" })
  fireEvent.keyDown(all[1], { key: "ArrowUp" })
  expect(document.activeElement).toBe(all[1])
})

it("draws a /22 as four boards, and a larger one by block", () => {
  show({ ...small, network: "10.0.4.0/22", size: 1024 })
  expect(screen.getAllByRole("group")).toHaveLength(4)
  cleanup()
  show({
    ...none,
    kind: "blocks",
    cells: [
      { cidr: "10.0.0.0/24", id: "p", status: "down", counts: { down: 1 } },
      { cidr: "10.0.1.0/24", id: null, status: null, counts: {} },
    ],
  })
  fireEvent.click(square(/10\.0\.0\.0/))
  expect(go.mock.calls[0][0].params).toEqual({ id: "p" })
  fireEvent.click(square(/10\.0\.1\.0/))
  expect(onBlock).toHaveBeenCalledWith("10.0.1.0/24")
})

it("lists what is wrong, or says that nothing is", () => {
  const all = vi.fn()
  const row = {
    id: "a",
    ip_address: "10.0.4.17",
    name: "nas",
    status: "down" as const,
    since: new Date(Date.now() - 46 * 60_000).toISOString(),
  }
  render(
    <ProblemSection
      board={{ ...none, problems: [row], problem_count: 3 }}
      onAll={all}
    />
  )
  expect(screen.getByText("for 46 min")).toBeTruthy()
  fireEvent.click(screen.getByRole("button", { name: "2 more" }))
  expect(all).toHaveBeenCalledWith("problem")
  cleanup()
  render(<ProblemSection board={none} onAll={all} />)
  expect(screen.getByText("All 2 addresses are up.")).toBeTruthy()
  cleanup()
  render(<ProblemSection board={{ ...none, checked: 0 }} onAll={all} />)
  expect(screen.getByText("No address is monitored.")).toBeTruthy()
})

it("says how many addresses it speaks for", () => {
  const text = (checked: number, up: number, total: number) =>
    fineText({ checked, up, total, fine_since: null })
  expect(text(1, 1, 4)).toBe("1 of 4 addresses is monitored. It is up.")
  expect(text(3, 3, 4)).toBe("3 of 4 addresses are monitored. All are up.")
  expect(text(3, 2, 4)).toBe("3 of 4 addresses are monitored. No problems.")
  expect(text(1, 1, 1)).toBe("The address is up.")
})
