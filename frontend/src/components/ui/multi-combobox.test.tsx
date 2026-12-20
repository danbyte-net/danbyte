// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { MultiCombobox } from "@/components/ui/multi-combobox"

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub)
  Element.prototype.scrollIntoView = () => {}
})
afterEach(cleanup)

const OPTIONS = [
  { value: "u:1", label: "Ada", tab: "u" },
  { value: "u:2", label: "Grace", tab: "u" },
  { value: "g:1", label: "NOC", tab: "g" },
]
const TABS = [
  { value: "u", label: "People" },
  { value: "g", label: "Groups" },
]

function open(onAdd = vi.fn()) {
  render(<MultiCombobox options={OPTIONS} tabs={TABS} onAdd={onAdd} />)
  fireEvent.click(screen.getByRole("combobox"))
  return onAdd
}

describe("MultiCombobox tabs", () => {
  it("lists only the open tab's rows", () => {
    open()
    expect(screen.getByText("Ada")).toBeTruthy()
    expect(screen.queryByText("NOC")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Groups" }))
    expect(screen.getByText("NOC")).toBeTruthy()
    expect(screen.queryByText("Ada")).toBeNull()
  })

  it("keeps ticks across tabs and adds them together", () => {
    const onAdd = open()
    fireEvent.click(screen.getByText("Ada"))
    fireEvent.click(screen.getByRole("button", { name: "Groups" }))
    fireEvent.click(screen.getByText("NOC"))
    fireEvent.click(screen.getByRole("button", { name: "Add 2" }))
    expect(onAdd).toHaveBeenCalledWith([
      expect.objectContaining({ value: "u:1" }),
      expect.objectContaining({ value: "g:1" }),
    ])
  })

  it("selects all of the open tab only", () => {
    const onAdd = open()
    fireEvent.click(screen.getByRole("button", { name: /Select all 2/ }))
    fireEvent.click(screen.getByRole("button", { name: "Add 2" }))
    expect(
      onAdd.mock.calls[0][0].map((o: { value: string }) => o.value)
    ).toEqual(["u:1", "u:2"])
  })

  it("searches within the open tab", () => {
    open()
    fireEvent.change(screen.getByPlaceholderText("Search…"), {
      target: { value: "noc" },
    })
    expect(screen.queryByText("NOC")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Groups" }))
    expect(screen.getByText("NOC")).toBeTruthy()
  })
})
