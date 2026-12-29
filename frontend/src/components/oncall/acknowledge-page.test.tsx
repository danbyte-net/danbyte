// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { LinkAnswer } from "@/lib/acknowledge"
import { AcknowledgePage } from "./acknowledge-page"

const { link } = vi.hoisted(() => ({ link: { token: "" } }))
vi.mock("@/lib/link-token", () => ({ useLinkToken: () => link.token }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { is_authenticated: false }, canDo: () => false }),
}))

const LOOK = "/api/oncall/acknowledge/look/"
const ACK = "/api/oncall/acknowledge/"

const OPEN: LinkAnswer = {
  contact_name: "Ann Holm",
  team_names: ["Network", "Servers"],
  alerts: [
    {
      title: "HTTPS is down",
      target: "10.0.0.7",
      severity: "critical",
      opened_at: "2026-12-26T12:00:00Z",
      state: "open",
      acknowledged_by: null,
      acknowledged_at: null,
    },
    {
      title: "Ping is down",
      target: "10.0.0.8",
      severity: "warning",
      opened_at: "2026-12-26T11:00:00Z",
      state: "resolved",
      acknowledged_by: null,
      acknowledged_at: null,
    },
  ],
}
const DONE: LinkAnswer = {
  ...OPEN,
  alerts: [
    {
      ...OPEN.alerts[0],
      state: "acknowledged",
      acknowledged_by: "Ann Holm",
      acknowledged_at: "2026-12-26T12:05:00Z",
    },
    OPEN.alerts[1],
  ],
}

let answers: Record<string, () => Response>
const fetchMock = vi.fn<(path: string, init: RequestInit) => Promise<Response>>(
  (path) => Promise.resolve(answers[path]())
)
const asked = () => fetchMock.mock.calls.map(([path]) => path)
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status })

beforeEach(() => {
  link.token = "tok"
  answers = { [LOOK]: () => json(OPEN), [ACK]: () => json(DONE) }
  fetchMock.mockClear()
  vi.stubGlobal("fetch", fetchMock)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("the acknowledge page", () => {
  it("only looks until the button is pressed", async () => {
    render(<AcknowledgePage />)
    const button = await screen.findByRole("button", { name: "Acknowledge" })
    screen.getByText("Ann Holm")
    screen.getByText("HTTPS is down")
    expect(asked()).toEqual([LOOK])

    fireEvent.click(button)
    await screen.findByText("Acknowledged")
    screen.getByText(/^Ann Holm, .*2026-12-26/)
    expect(asked()).toEqual([LOOK, ACK])
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("takes a reported problem with the same button", async () => {
    const problem = {
      number: "P-12",
      object: "srv-mail-01",
      text: "Mail doesn't open.",
      affected: "everybody" as const,
      reported_at: "2026-12-26T12:00:00Z",
      state: "open" as const,
      acknowledged_by: null,
      acknowledged_at: null,
    }
    answers[LOOK] = () => json({ ...OPEN, alerts: [], problems: [problem] })
    answers[ACK] = () =>
      json({
        ...OPEN,
        alerts: [],
        problems: [
          {
            ...problem,
            state: "acknowledged",
            acknowledged_by: "Ann Holm",
            acknowledged_at: "2026-12-26T12:05:00Z",
          },
        ],
      })
    render(<AcknowledgePage />)
    const button = await screen.findByRole("button", { name: "Take" })
    screen.getByText("Mail doesn't open.")
    screen.getByText("Everybody")
    fireEvent.click(button)
    await screen.findByText("Taken")
    expect(asked()).toEqual([LOOK, ACK])
  })

  it("sends the token in the body only, without the session", async () => {
    render(<AcknowledgePage />)
    fireEvent.click(await screen.findByRole("button", { name: "Acknowledge" }))
    await screen.findByText("Acknowledged")
    for (const [path, init] of fetchMock.mock.calls) {
      expect(path).not.toContain("tok")
      expect(init).toMatchObject({
        method: "POST",
        body: '{"token":"tok"}',
        credentials: "omit",
        referrerPolicy: "no-referrer",
      })
    }
  })

  it("says that a link has ended, and nothing more", async () => {
    answers[LOOK] = () => json({ detail: "This link has ended." }, 404)
    render(<AcknowledgePage />)
    await screen.findByText("This link has ended.")
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("keeps the alerts and the button when it did not work", async () => {
    answers[ACK] = () => json({ detail: "throttled" }, 429)
    render(<AcknowledgePage />)
    const button = await screen.findByRole("button", { name: "Acknowledge" })
    fireEvent.click(button)
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Too many tries. Wait a minute."
    )
    screen.getByText("HTTPS is down")
    await waitFor(() => expect(button).toHaveProperty("disabled", false))
  })

  it("can look again when Danbyte did not answer", async () => {
    answers[LOOK] = () => json({}, 502)
    render(<AcknowledgePage />)
    const again = await screen.findByRole("button", { name: "Try again" })
    answers[LOOK] = () => json(OPEN)
    fireEvent.click(again)
    await screen.findByRole("button", { name: "Acknowledge" })
  })

  it("asks nothing without a token", () => {
    link.token = ""
    render(<AcknowledgePage />)
    screen.getByText("Open the link in the mail again.")
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
