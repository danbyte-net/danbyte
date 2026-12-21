// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { Combobox } from "@/components/ui/combobox"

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
  { value: "c1", label: "Acme NOC", tab: "contacts" },
  {
    value: "user:1",
    label: "Ada",
    tab: "people",
    leading: <span data-testid="ada-avatar" />,
  },
]
const TABS = [
  { value: "contacts", label: "Contacts", emptyText: "No contacts." },
  { value: "people", label: "People", emptyText: "No people." },
]

function open(value: string | null = null, onChange = vi.fn()) {
  render(
    <Combobox
      value={value}
      onChange={onChange}
      options={OPTIONS}
      tabs={TABS}
      aria-label="Contact"
    />
  )
  fireEvent.click(screen.getByRole("combobox"))
  return onChange
}

describe("Combobox tabs", () => {
  it("lists only the open tab's rows", () => {
    open()
    expect(screen.getByText("Acme NOC")).toBeTruthy()
    expect(screen.queryByText("Ada")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "People" }))
    expect(screen.getByText("Ada")).toBeTruthy()
    expect(screen.getByTestId("ada-avatar")).toBeTruthy()
    expect(screen.queryByText("Acme NOC")).toBeNull()
  })

  it("picks from another tab", () => {
    const onChange = open()
    fireEvent.click(screen.getByRole("button", { name: "People" }))
    fireEvent.click(screen.getByText("Ada"))
    expect(onChange).toHaveBeenCalledWith("user:1")
  })

  it("opens on the selected row's tab and shows its leading mark", () => {
    open("user:1")
    expect(screen.getAllByTestId("ada-avatar").length).toBeGreaterThan(1)
    expect(screen.queryByText("Acme NOC")).toBeNull()
  })

  it("uses the tab's empty text", () => {
    open()
    fireEvent.change(screen.getByPlaceholderText("Search…"), {
      target: { value: "zzz" },
    })
    expect(screen.getByText("No contacts.")).toBeTruthy()
  })

  it("without tabs lists everything as before", () => {
    render(
      <Combobox
        value={null}
        onChange={vi.fn()}
        options={OPTIONS}
        aria-label="Contact"
      />
    )
    fireEvent.click(screen.getByRole("combobox"))
    expect(screen.getByText("Acme NOC")).toBeTruthy()
    expect(screen.getByText("Ada")).toBeTruthy()
    expect(screen.queryByRole("button", { name: "People" })).toBeNull()
  })
})
