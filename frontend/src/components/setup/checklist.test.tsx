// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { Checklist, ChecklistItem } from "@/lib/api"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"

import { ChecklistCard, cardVisible, nextItems } from "./checklist"

// The dashboard's getting-started card: compact, the next few items, Show
// all, Dismiss, and nothing at all for a user with nothing to do.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))

function item(id: string, done = false): ChecklistItem {
  return {
    id,
    title: `Do ${id}`,
    detail: `About ${id}`,
    to: "/sites",
    docs: "x/",
    done,
  }
}

function list(items: ChecklistItem[], dismissed = false): Checklist {
  return {
    items,
    done: items.filter((i) => i.done).length,
    total: items.length,
    dismissed,
  }
}

const ITEMS = [item("a", true), item("b"), item("c"), item("d"), item("e")]

beforeEach(() => apiMock.mockReset())
afterEach(cleanup)

describe("cardVisible", () => {
  it("hides when dismissed, empty or all done", () => {
    expect(cardVisible(undefined)).toBe(false)
    expect(cardVisible(list([]))).toBe(false)
    expect(cardVisible(list(ITEMS, true))).toBe(false)
    expect(cardVisible(list([item("a", true)]))).toBe(false)
    expect(cardVisible(list(ITEMS))).toBe(true)
  })
  it("folds to the next open items", () => {
    expect(nextItems(ITEMS).map((i) => i.id)).toEqual(["b", "c", "d"])
  })
})

describe("ChecklistCard", () => {
  it("shows progress and the next three, then all", async () => {
    apiMock.mockResolvedValue(list(ITEMS))
    mountWithRouter(() => <ChecklistCard />)
    expect(await screen.findByText("1 of 5")).toBeTruthy()
    expect(screen.getByText("Do b")).toBeTruthy()
    expect(screen.queryByText("Do e")).toBeNull()
    expect(screen.queryByText("Do a")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: /Show all/ }))
    expect(screen.getByText("Do e")).toBeTruthy()
    expect(screen.getByText("Do a")).toBeTruthy()
  })

  it("links each open item to its page", async () => {
    apiMock.mockResolvedValue(list([item("b")]))
    mountWithRouter(() => <ChecklistCard />)
    const open = await screen.findByRole("link", { name: /Open/ })
    expect(open.getAttribute("href")).toBe("/sites")
  })

  it("renders nothing for a user with nothing to do", async () => {
    apiMock.mockResolvedValue(list([]))
    const { container } = mountWithRouter(() => <ChecklistCard />)
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(container.querySelector("section")).toBeNull()
  })

  it("dismisses", async () => {
    apiMock.mockImplementation((path) =>
      Promise.resolve(
        String(path).endsWith("dismiss/") ? list(ITEMS, true) : list(ITEMS)
      )
    )
    mountWithRouter(() => <ChecklistCard />)
    fireEvent.click(await screen.findByRole("button", { name: /Dismiss/ }))
    await waitFor(() =>
      expect(screen.queryByText("Getting started")).toBeNull()
    )
    const call = apiMock.mock.calls.find(([p]) =>
      String(p).endsWith("dismiss/")
    )
    expect(call?.[1]?.body).toBe(JSON.stringify({ dismissed: true }))
  })
})
