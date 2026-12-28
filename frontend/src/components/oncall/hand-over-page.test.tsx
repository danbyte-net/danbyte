// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { LinkHandOvers } from "@/lib/acknowledge"
import { HandOverPage } from "./hand-over-page"

vi.mock("@/lib/link-token", () => ({ useLinkToken: () => "tok" }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { is_authenticated: false }, canDo: () => false }),
}))

const LOOK = "/api/oncall/hand-over-link/look/"
const ANSWER = "/api/oncall/hand-over-link/"
const asks = (state: "open" | "accepted" | "declined"): LinkHandOvers => ({
  contact_name: "Eva Skov",
  requests: [
    {
      id: "h1",
      state,
      team_name: "Network",
      asker_name: "Ann Holm",
      start: "2026-12-28T07:00:00Z",
      end: "2027-01-04T07:00:00Z",
      note: "Dentist",
    },
  ],
})

let answer: () => Response
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status })
const fetchMock = vi.fn((path: string, _init: RequestInit) =>
  Promise.resolve(path === LOOK ? json(asks("open")) : answer())
)

beforeEach(() => {
  fetchMock.mockClear()
  vi.stubGlobal("fetch", fetchMock)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("the page of a hand-over", () => {
  it("only looks until an answer is pressed", async () => {
    answer = () => json(asks("accepted"))
    render(<HandOverPage />)
    const yes = await screen.findByRole("button", { name: "Yes" })
    screen.getByText("Dentist")
    expect(fetchMock.mock.calls.map(([p]) => p)).toEqual([LOOK])
    fireEvent.click(yes)
    await screen.findByText("Accepted")
    const [path, init] = fetchMock.mock.calls[1]
    expect(path).toBe(ANSWER)
    expect(init).toMatchObject({
      body: '{"token":"tok","id":"h1","accept":true}',
      credentials: "omit",
      referrerPolicy: "no-referrer",
    })
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("says no", async () => {
    answer = () => json(asks("declined"))
    render(<HandOverPage />)
    fireEvent.click(await screen.findByRole("button", { name: "No" }))
    await screen.findByText("Declined")
    expect(fetchMock.mock.calls[1][1].body).toContain('"accept":false')
  })

  it("says why a yes was refused, and keeps the question", async () => {
    answer = () => json({ detail: ["Eva Skov is away in this time."] }, 400)
    render(<HandOverPage />)
    fireEvent.click(await screen.findByRole("button", { name: "Yes" }))
    await screen.findByText("Eva Skov is away in this time.")
    screen.getByRole("button", { name: "No" })
  })

  it("says when the link has ended", async () => {
    answer = () => json({ detail: "x" }, 404)
    render(<HandOverPage />)
    fireEvent.click(await screen.findByRole("button", { name: "Yes" }))
    await screen.findByText("This link has ended.")
    expect(screen.queryByRole("button")).toBeNull()
  })
})
