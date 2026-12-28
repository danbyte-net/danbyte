// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const TOKEN = "s3cr3t-Token_1"

const listen = vi.spyOn(window, "addEventListener")

/** Loads the module as a page load at this address does. */
async function openAt(address: string) {
  // The page before is gone, and so are its listeners.
  for (const [type, told] of listen.mock.calls)
    window.removeEventListener(type, told)
  listen.mockClear()
  window.history.replaceState({ key: "k1" }, "", address)
  vi.resetModules()
  return import("./link-token")
}

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
})
afterEach(cleanup)

describe("the token of an acknowledge link", () => {
  it("is out of the address as soon as the page loads", async () => {
    const before = window.history.length
    const { useLinkToken } = await openAt(`/acknowledge#${TOKEN}`)
    expect(window.location.href).not.toContain(TOKEN)
    expect(window.location.pathname).toBe("/acknowledge")
    // Replaced, not added: Back does not lead to it.
    expect(window.history.length).toBe(before)
    expect(window.history.state).toEqual({ key: "k1" })
    expect(renderHook(() => useLinkToken()).result.current).toBe(TOKEN)
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })

  it("is taken from another link in the same tab", async () => {
    const { useLinkToken } = await openAt(`/acknowledge#${TOKEN}`)
    const { result } = renderHook(() => useLinkToken())
    act(() => {
      window.history.replaceState(null, "", "/acknowledge#second")
      window.dispatchEvent(new PopStateEvent("popstate"))
    })
    expect(result.current).toBe("second")
    expect(window.location.hash).toBe("")
  })

  it("is taken from the link that answers a hand-over", async () => {
    const { useLinkToken } = await openAt(`/hand-over#${TOKEN}`)
    expect(window.location.href).not.toContain(TOKEN)
    expect(renderHook(() => useLinkToken()).result.current).toBe(TOKEN)
  })

  it("leaves the part after the # of other pages alone", async () => {
    const { useLinkToken } = await openAt("/settings/email#email.server")
    expect(window.location.hash).toBe("#email.server")
    expect(renderHook(() => useLinkToken()).result.current).toBe("")
  })
})
