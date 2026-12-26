// @vitest-environment jsdom
import { Suspense } from "react"
import type { ComponentType } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

import { ApiError } from "@/lib/api"
import { askForProof } from "@/lib/prove"
import { ProveDialogHost } from "@/components/prove-dialog"
import { useLocksLogins } from "@/components/settings/locks-logins"
import { Route } from "@/routes/confirmed"

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))

// Braces: what a hook returns is called afterwards.
beforeEach(() => {
  apiMock.mockReset()
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe("the page an identity provider sends its window to", () => {
  const show = async (search: object) => {
    vi.spyOn(Route, "useSearch").mockReturnValue(search)
    const Page = Route.options.component as ComponentType & {
      preload?: () => Promise<unknown>
    }
    await Page.preload?.()
    render(
      <Suspense>
        <Page />
      </Suspense>
    )
  }

  it("hands the ticket in, and closes only when it counted", async () => {
    const close = vi.spyOn(window, "close").mockImplementation(() => {})
    apiMock.mockResolvedValue({})
    await show({ ticket: "t1" })
    expect(close).not.toHaveBeenCalled()
    await waitFor(() => expect(close).toHaveBeenCalled())
    expect(JSON.parse(apiMock.mock.calls[0][1].body)).toEqual({ ticket: "t1" })
  })

  it("says why it didn't", async () => {
    apiMock.mockImplementation(async () => {
      throw new ApiError(403, {
        code: "not_here",
      })
    })
    await show({ ticket: "t1" })
    expect(
      await screen.findByText(/This wasn't started in this browser/)
    ).toBeTruthy()
  })
})

describe("the same page opened by a link", () => {
  it("shows none of the text the link brings", async () => {
    vi.spyOn(Route, "useSearch").mockReturnValue({
      problem: "Call 555-0100",
    } as never)
    const Page = Route.options.component as ComponentType
    render(
      <Suspense>
        <Page />
      </Suspense>
    )
    expect(await screen.findByText(/That didn't work\./)).toBeTruthy()
    expect(screen.queryByText(/555/)).toBeNull()
  })
})

describe("the question who is there", () => {
  it("says what the provider left out, and what to do instead", async () => {
    apiMock.mockResolvedValue({
      method: "sso",
      provider: "Entra",
      seconds_left: 0,
      said: "Ask an administrator to add the auth_time claim.",
    })
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ProveDialogHost />
      </QueryClientProvider>
    )
    askForProof({
      to: "use AD admin",
      hint: "You can type a login instead.",
    }).catch(() => {})
    expect(
      await screen.findByText(/auth_time claim\. You can type a login instead/)
    ).toBeTruthy()
    expect(screen.getByText("To use AD admin.")).toBeTruthy()
  })
})

describe("saving where people sign in", () => {
  function Form({ go }: { go: () => void }) {
    const locks = useLocksLogins("tenant")
    return (
      <>
        {locks.dialog}
        <button onClick={() => void locks.ask({ a: 1 }, go)}>Save</button>
      </>
    )
  }

  it("says how many people it locks first", async () => {
    const go = vi.fn()
    apiMock.mockResolvedValue({ people: 3 })
    render(<Form go={go} />)
    fireEvent.click(screen.getByText("Save"))
    expect(
      await screen.findByText("Save and lock the saved logins of 3 users?")
    ).toBeTruthy()
    expect(go).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText("Save and lock"))
    expect(go).toHaveBeenCalledOnce()
  })

  it("asks nothing when it is nobody", async () => {
    const go = vi.fn()
    apiMock.mockResolvedValue({ people: 0 })
    render(<Form go={go} />)
    fireEvent.click(screen.getByText("Save"))
    await waitFor(() => expect(go).toHaveBeenCalledOnce())
  })
})
