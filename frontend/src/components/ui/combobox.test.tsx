// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { Combobox, valueNote } from "@/components/ui/combobox"
import { noteHeldEntries } from "@/lib/held-entries"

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

describe("Combobox with a value local to another site", () => {
  it("reads by its name and stays pickable", () => {
    noteHeldEntries({
      local_elsewhere: {
        role_id: { id: "r-b", name: "Core-b", site: "site-02" },
      },
    })
    const props = { onChange: vi.fn(), options: OPTIONS, "aria-label": "Role" }
    const { rerender } = render(<Combobox {...props} value="r-b" />)
    const trigger = screen.getByRole("combobox", { name: "Role" })
    expect(trigger.textContent).toContain("Core-b")
    expect(valueNote(OPTIONS, "r-b")).toBe("Local to site-02")
    // Swapped for another by mistake, it can be put back.
    rerender(<Combobox {...props} value="c1" />)
    fireEvent.click(trigger)
    expect(screen.getByText("Core-b")).toBeTruthy()
    expect(screen.getByText("Local to site-02")).toBeTruthy()
  })
})
