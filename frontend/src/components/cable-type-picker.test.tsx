// @vitest-environment jsdom
import { useState } from "react"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type * as Api from "@/lib/api"
import type { CableTypeChoice } from "@/lib/api"
import { CableTypePicker } from "./cable-type-picker"

const { apiMock, rights } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string) => Promise<unknown>>(),
  rights: { view: true },
}))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ canDo: () => rights.view }) }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof Api>()),
  api: apiMock,
}))

const choice = (
  id: string,
  label: string,
  recent = false
): CableTypeChoice => ({
  id,
  cable_type: { id: "t1", name: "Cat6A patch" },
  label,
  manufacturer: "Example Cables",
  part_number: `P-${id}`,
  medium: "cat6a",
  color: "#2563eb",
  length: "2",
  length_unit: "m",
  fiber_count: null,
  recent,
})

const all = [
  choice("a", "Cat6A patch, red, 1 m", true),
  choice("b", "Cat6A patch, blue, 1 m"),
]
const found = choice("c", "Cat6A patch, blue, 2 m")

const picked = vi.fn()
function Form({ held }: { held?: { id: string; name: string } }) {
  const [value, setValue] = useState(held ?? null)
  return (
    <CableTypePicker
      value={value}
      onPick={(c) => {
        picked(c)
        setValue(c?.cable_type ?? null)
      }}
    />
  )
}
function show(held?: { id: string; name: string }) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Form held={held} />
    </QueryClientProvider>
  )
}

// The list measures itself and scrolls to the marked row.
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
)
Element.prototype.scrollIntoView = () => {}

beforeEach(() => {
  picked.mockReset()
  rights.view = true
  apiMock.mockReset().mockImplementation((path) => {
    const q = new URL(path, "http://x").searchParams.get("q")
    return Promise.resolve({ results: q ? [found] : all })
  })
})
afterEach(cleanup)

describe("CableTypePicker", () => {
  it("shows the last used first, under a heading", async () => {
    show()
    fireEvent.click(screen.getByRole("combobox", { name: "Cable type" }))
    await screen.findByText("Last used")
    expect(screen.getByText("Cat6A patch, blue, 1 m")).toBeTruthy()
    expect(screen.getByText("Example Cables · P-a")).toBeTruthy()
  })

  it("takes the first answer to what is typed on Enter, without waiting", async () => {
    show()
    fireEvent.click(screen.getByRole("combobox", { name: "Cable type" }))
    await screen.findByText("Last used")
    const box = screen.getByPlaceholderText("cat6a blue 2")
    fireEvent.change(box, { target: { value: "cat6a blue 2" } })
    fireEvent.keyDown(box, { key: "Enter" })
    await waitFor(() => expect(picked).toHaveBeenCalledTimes(1))
    expect(picked).toHaveBeenCalledWith(found)
    // The type's name stays on the button, also when no option has its id.
    await waitFor(() =>
      expect(
        screen.getByRole("combobox", { name: "Cable type" }).textContent
      ).toContain("Cat6A patch")
    )
  })

  it("asks for types the cable's ends may have", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <CableTypePicker
          value={null}
          onPick={picked}
          ports={[
            { kind: "interface", id: "i1" },
            { kind: "front_port", id: "f1" },
          ]}
        />
      </QueryClientProvider>
    )
    fireEvent.click(screen.getByRole("combobox", { name: "Cable type" }))
    await screen.findByText("Last used")
    const url = new URL(apiMock.mock.calls[0][0], "http://x")
    expect(url.searchParams.getAll("port")).toEqual([
      "interface:i1",
      "front_port:f1",
    ])
  })

  it("offers no empty choice while something is typed", async () => {
    show()
    fireEvent.click(screen.getByRole("combobox", { name: "Cable type" }))
    await screen.findByText("No cable type")
    fireEvent.change(screen.getByPlaceholderText("cat6a blue 2"), {
      target: { value: "cat" },
    })
    expect(screen.queryByText("No cable type")).toBeNull()
  })

  it("is not there without the right to view types, unless one is set", () => {
    rights.view = false
    show()
    expect(screen.queryByText("Cable type")).toBeNull()
    cleanup()
    show({ id: "t1", name: "Cat6A patch" })
    const button = screen.getByRole<HTMLButtonElement>("combobox")
    expect(button.disabled).toBe(true)
    expect(button.textContent).toContain("Cat6A patch")
  })
})
