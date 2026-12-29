// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { useState } from "react"

import { countText } from "@/lib/tab-count"
import { groupCount, GroupedTabs } from "./grouped-tabs"
import type { GroupedTab } from "./grouped-tabs"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as unknown as Record<string, unknown>).ResizeObserver ??=
  ResizeObserverStub
// jsdom has no CSS.escape, which the menus ask for.
vi.stubGlobal("CSS", { escape: (s: string) => s })

const { apiMock, saved } = vi.hoisted(() => ({
  apiMock: vi.fn(),
  saved: { pins: {} },
}))
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  api: apiMock,
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me: { id: 7 } }) }))
vi.mock("@/lib/use-url-tab", () => ({ usePagePattern: () => "/devices/$id" }))

const TABS: GroupedTab[] = [
  { value: "overview", label: "Overview" },
  { value: "monitoring", label: "Checks", group: "Monitoring" },
  { value: "snmp", label: "SNMP", group: "Monitoring", count: 3 },
  { value: "routing", label: "Routing", group: "Connections" },
  { value: "flows", label: "Flows", group: "Connections" },
  { value: "journal", label: "Journal", group: "Records" },
  { value: "history", label: "Change log", group: "Records" },
]

function Bar({
  start = "overview",
  items = TABS,
}: {
  start?: string
  items?: GroupedTab[]
}) {
  const [tab, setTab] = useState(start)
  return (
    <>
      <GroupedTabs items={items} value={tab} onValueChange={setTab} />
      <p data-testid="tab">{tab}</p>
      <input aria-label="Search" />
    </>
  )
}

async function mount(start?: string, items?: GroupedTab[]) {
  const qc = new QueryClient()
  render(
    <QueryClientProvider client={qc}>
      <Bar start={start} items={items} />
    </QueryClientProvider>
  )
  await waitFor(() => expect(qc.getQueryData(["user-prefs"])).toBeTruthy())
}

const button = (name: string | RegExp) => screen.getByRole("button", { name })
const tab = () => screen.getByTestId("tab").textContent
const menu = () => screen.queryByRole("menu")
const move = (el: Element, x: number, y = 10) =>
  fireEvent.pointerMove(el, { pointerType: "mouse", clientX: x, clientY: y })
/** A mouse press: `detail` is what tells it from a keyboard's click. */
const press = (el: Element, pointerType = "mouse") => {
  fireEvent.pointerDown(el, { pointerType, button: 0 })
  fireEvent.click(el, { detail: 1 })
}
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

beforeEach(() => {
  saved.pins = {}
  apiMock.mockImplementation(async (_path: string, init?: RequestInit) => {
    if (init?.method === "PUT")
      saved.pins = JSON.parse(init.body as string).tab_pins
    return { values: { tab_pins: saved.pins }, defaults: {}, user_set: [] }
  })
  // jsdom's PointerEvent lacks pointerType.
  if (!("PointerEvent" in window) || !("pointerType" in PointerEvent.prototype))
    window.PointerEvent = class extends MouseEvent {
      pointerType: string
      constructor(type: string, init: PointerEventInit = {}) {
        super(type, init)
        this.pointerType = init.pointerType ?? ""
      }
    } as never
})
afterEach(() => {
  vi.useRealTimers()
  cleanup()
  window.localStorage.clear()
})

describe("GroupedTabs", () => {
  it("names the open tab on its group, and marks only that button", async () => {
    await mount("snmp")
    const group = button("Monitoring SNMP 3")
    expect(group.getAttribute("aria-current")).toBe("page")
    expect(group.getAttribute("aria-haspopup")).toBe("menu")
    expect(button("Connections").getAttribute("aria-current")).toBeNull()
  })

  it("shows what is in a group together while none of it is open", async () => {
    await mount()
    expect(button("Monitoring 3")).toBeTruthy()
    // Nothing counted, nothing shown.
    expect(button("Connections")).toBeTruthy()
    const of = (...counts: GroupedTab["count"][]) =>
      groupCount(
        counts.map((count, i) => ({ value: `${i}`, label: "", count }))
      )
    expect(of(2, undefined, "3", null, 0)).toBe(5)
    expect(of(0, undefined, "-")).toBeUndefined()
    // Empty, and every tab is counted.
    expect(of(0, 0)).toBe(0)
    expect(of(0, "")).toBeUndefined()
  })

  it("counts every tab of a group with a tab of its own name", async () => {
    const group = "Equipment"
    const items: GroupedTab[] = [
      { value: "overview", label: "Overview" },
      { value: "equipment", label: "Equipment", group, count: 0 },
      { value: "vms", label: "Virtual machines", group, count: 1 },
      { value: "vlans", label: "VLANs", group: "Network", count: 0 },
      { value: "circuits", label: "Circuits", group: "Network", count: 0 },
    ]
    await mount("overview", items)
    expect(button("Equipment 1")).toBeTruthy()
    expect(button("Network 0")).toBeTruthy()
    cleanup()
    await mount("equipment", items)
    expect(button("Equipment 0")).toBeTruthy()
  })

  it("shows what a scan found beside the count", () => {
    expect(countText({ count: 2, found: 5 })).toBe("2 · 5 found")
    expect(countText({ count: 0, found: 5 })).toBe("5 found")
    expect(countText({ count: 2, found: 0 })).toBe("2")
    expect(countText({ count: undefined })).toBe("")
  })

  it("opens the tab last used in a group, else its first", async () => {
    await mount("snmp")
    press(button("Connections"))
    expect(tab()).toBe("routing")
    press(button("Monitoring 3"))
    expect(tab()).toBe("snmp")
    expect(menu()).toBeNull()
    // The open group's own name shows its menu instead.
    press(button("Monitoring SNMP 3"))
    expect(menu()).toBeTruthy()
    press(button("Monitoring SNMP 3"))
    expect(menu()).toBeNull()
  })

  it("opens on hover after a rest, swaps at once, and closes on leaving", async () => {
    await mount()
    vi.useFakeTimers()
    move(button("Monitoring 3"), 100)
    expect(menu()).toBeNull()
    await wait(130)
    expect(within(menu()!).getByText("SNMP")).toBeTruthy()
    move(button("Connections"), 200)
    await wait(0)
    expect(within(menu()!).getByText("Routing")).toBeTruthy()
    move(button("Overview"), 20)
    await wait(100)
    expect(menu()).toBeTruthy()
    await wait(150)
    expect(menu()).toBeNull()
  })

  it("opens nothing for a pointer that only passes", async () => {
    await mount()
    vi.useFakeTimers()
    move(button("Monitoring 3"), 100)
    await wait(60)
    move(button("Overview"), 20)
    await wait(300)
    expect(menu()).toBeNull()
  })

  it("leaves a pressed group closed until the pointer has left it", async () => {
    await mount()
    vi.useFakeTimers()
    const group = button("Monitoring 3")
    move(group, 100)
    press(group)
    move(group, 140)
    await wait(300)
    expect(menu()).toBeNull()
    move(button("Overview"), 20)
    move(group, 100)
    await wait(130)
    expect(menu()).toBeTruthy()
  })

  it("doesn't take the focus from a field on hover", async () => {
    await mount()
    screen.getByLabelText("Search").focus()
    vi.useFakeTimers()
    move(button("Monitoring 3"), 100)
    await wait(130)
    expect(menu()).toBeTruthy()
    expect(document.activeElement).toBe(screen.getByLabelText("Search"))
    fireEvent.keyDown(document.activeElement!, { key: "Escape" })
    await wait(10)
    expect(menu()).toBeNull()
    expect(document.activeElement).toBe(screen.getByLabelText("Search"))
  })

  it("opens the menu on the first touch", async () => {
    await mount()
    press(button("Monitoring 3"), "touch")
    expect(menu()).toBeTruthy()
    expect(tab()).toBe("overview")
  })

  it("works from the keyboard", async () => {
    await mount()
    button("Overview").focus()
    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" })
    expect(document.activeElement).toBe(button("Monitoring 3"))
    fireEvent.keyDown(document.activeElement!, { key: "Enter" })
    const first = await screen.findByRole("menuitem", { name: "Checks" })
    await waitFor(() => expect(document.activeElement).toBe(first))
    fireEvent.keyDown(first, { key: "ArrowRight" })
    expect(document.activeElement).toBe(
      screen.getByRole("menuitemcheckbox", { name: "Pin Checks" })
    )
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" })
    expect(document.activeElement).toBe(
      screen.getByRole("menuitem", { name: /SNMP/ })
    )
    fireEvent.keyDown(document.activeElement!, { key: "Enter" })
    expect(tab()).toBe("snmp")
  })

  it("pins a tab onto the bar and back, saved per page type", async () => {
    saved.pins = { "/sites/$id": ["racks"] }
    await mount()
    press(button("Connections"), "touch")
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Pin Flows" }))
    expect(tab()).toBe("overview")
    await waitFor(() =>
      expect(saved.pins).toEqual({
        "/sites/$id": ["racks"],
        "/devices/$id": ["flows"],
      })
    )
    press(button("Flows"))
    expect(tab()).toBe("flows")
    // What is left of the group is one tab: it stands on the bar itself.
    expect(button("Routing")).toBeTruthy()
    fireEvent.click(button("Unpin Flows"))
    expect(
      await screen.findByRole("button", { name: "Connections Flows" })
    ).toBeTruthy()
  })
})
