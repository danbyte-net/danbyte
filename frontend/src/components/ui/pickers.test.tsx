// @vitest-environment jsdom
import { readFileSync, readdirSync } from "node:fs"
import { useState } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { DateTimeSettings } from "@/lib/api"
import {
  FormDate,
  FormDateTime,
  FormFromTo,
  FormTime,
} from "@/components/forms"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"

const me = vi.hoisted(() => ({ datetime: {} as DateTimeSettings }))
vi.mock("@/lib/use-me", () => ({ useMe: () => ({ me }) }))

beforeEach(() => {
  me.datetime = {
    date_format: "YYYY-MM-DD",
    time_style: "24h",
    timezone: "Europe/Copenhagen",
  }
})
afterEach(cleanup)

type Kind = typeof FormDateTime
function mount(Picker: Kind, initial = "", props = {}) {
  const seen = vi.fn()
  const submit = vi.fn((e: React.FormEvent) => e.preventDefault())
  function Form() {
    const [value, setValue] = useState(initial)
    return (
      <form onSubmit={submit}>
        <Picker
          label="When"
          value={value}
          onChange={(v) => {
            seen(v)
            setValue(v)
          }}
          {...props}
        />
        <button>Save</button>
      </form>
    )
  }
  render(<Form />)
  return {
    seen,
    submit,
    box: () => screen.getByLabelText<HTMLInputElement>("When"),
  }
}
const type = (box: HTMLInputElement, text: string) => {
  fireEvent.change(box, { target: { value: text } })
  fireEvent.blur(box)
}
const NIGHT = "2026-12-23T22:00:00Z"

describe("DateTimePicker", () => {
  it("shows a moment in the person's format, clock and zone", () => {
    const { box } = mount(FormDateTime, NIGHT)
    expect(box().value).toBe("2026-12-23 23:00")
    cleanup()
    me.datetime = {
      date_format: "MM/DD/YYYY",
      time_style: "12h",
      timezone: "America/New_York",
    }
    expect(mount(FormDateTime, NIGHT).box().value).toBe("12/23/2026 5:00 PM")
  })

  it("takes typed text and hands back UTC", () => {
    const { box, seen } = mount(FormDateTime, NIGHT)
    type(box(), "2230")
    expect(seen).toHaveBeenLastCalledWith("2026-12-23T21:30:00.000Z")
    expect(box().value).toBe("2026-12-23 22:30")
    type(box(), "")
    expect(seen).toHaveBeenLastCalledWith("")
  })

  it("leaves a value alone that was only looked at", () => {
    const { box, seen } = mount(FormDateTime, "2026-12-23T22:00:31.5Z")
    fireEvent.focus(box())
    type(box(), "2026-12-23 23:00")
    expect(seen).not.toHaveBeenCalled()
  })

  it("says what it cannot read and holds the form", () => {
    const { box, seen, submit } = mount(FormDateTime, NIGHT)
    type(box(), "next week")
    expect(screen.getByRole("alert").textContent).toContain("next week")
    expect(box().value).toBe("next week")
    expect(box().validity.customError).toBe(true)
    expect(seen).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText("Save"))
    expect(submit).not.toHaveBeenCalled()
    type(box(), "2026-12-24")
    expect(seen).toHaveBeenLastCalledWith("2026-12-24T22:00:00.000Z")
    expect(screen.queryByRole("alert")).toBeNull()
  })

  it("does not move a time the clocks skip", () => {
    const { box, seen } = mount(FormDateTime, NIGHT)
    type(box(), "2026-03-29 02:30")
    expect(screen.getByRole("alert").textContent).toContain("doesn't exist")
    expect(seen).not.toHaveBeenCalled()
  })

  it("asks which one when the clocks say a time twice", () => {
    const { box, seen } = mount(FormDateTime, NIGHT)
    type(box(), "2026-10-25 02:30")
    expect(seen).toHaveBeenLastCalledWith("2026-10-25T00:30:00.000Z")
    fireEvent.click(box())
    fireEvent.click(screen.getByRole("button", { name: "CET" }))
    expect(seen).toHaveBeenLastCalledWith("2026-10-25T01:30:00.000Z")
    expect(box().value).toBe("2026-10-25 02:30")
  })

  it("steps the part the caret is in", () => {
    const { box, seen } = mount(FormDateTime, NIGHT)
    const step = (at: number, key: string) => {
      box().setSelectionRange(at, at)
      fireEvent.keyDown(box(), { key })
    }
    step(12, "ArrowUp")
    expect(box().value).toBe("2026-12-24 00:00")
    step(15, "ArrowDown")
    expect(box().value).toBe("2026-12-23 23:59")
    step(3, "ArrowUp")
    expect(box().value).toBe("2026-12-24 23:59")
    expect(seen).toHaveBeenCalledTimes(3)
  })

  it("picks the day and the time from one popover", () => {
    const { seen } = mount(FormDateTime, NIGHT)
    fireEvent.click(
      screen.getByRole("button", { name: "Pick a date and time" })
    )
    fireEvent.click(screen.getByRole("button", { name: /24 December 2026/ }))
    fireEvent.click(screen.getByRole("option", { name: "21" }))
    const minutes = screen.getByRole("listbox", { name: "Minute" })
    expect(minutes.querySelectorAll("[role=option]")).toHaveLength(12)
    fireEvent.click(screen.getAllByRole("option", { name: "35" })[0])
    expect(seen).toHaveBeenLastCalledWith("2026-12-24T20:35:00.000Z")
  })

  it("keeps to its limits", () => {
    const { box, seen } = mount(FormDateTime, NIGHT, { max: NIGHT })
    type(box(), "2026-12-24 01:00")
    expect(screen.getByRole("alert").textContent).toBe(
      "Must be 2026-12-23 23:00 or earlier."
    )
    expect(seen).not.toHaveBeenCalled()
  })
})

describe("DatePicker and TimePicker", () => {
  it("move by keyboard in the month", () => {
    const { seen } = mount(FormDate, "2026-12-31")
    fireEvent.click(screen.getByRole("button", { name: "Pick a date" }))
    const grid = screen.getByRole("grid")
    fireEvent.keyDown(grid, { key: "ArrowRight" })
    expect(document.activeElement?.getAttribute("aria-label")).toBe(
      "Friday, 1 January 2027"
    )
    fireEvent.keyDown(grid, { key: "PageDown" })
    fireEvent.click(document.activeElement!)
    expect(seen).toHaveBeenLastCalledWith("2027-02-01")
  })

  it("read and write a time on a 12-hour clock", () => {
    me.datetime.time_style = "12h"
    const { box, seen } = mount(FormTime, "13:07")
    expect(box().value).toBe("1:07 PM")
    fireEvent.click(box())
    // A typed minute is in the list while it is set.
    expect(screen.getByRole("option", { name: "07" })).toBeTruthy()
    fireEvent.click(screen.getByRole("option", { name: "AM" }))
    expect(seen).toHaveBeenLastCalledWith("01:07")
    type(box(), "11pm")
    expect(seen).toHaveBeenLastCalledWith("23:00")
  })

  it("closes on Escape and leaves the dialog open", () => {
    const close = vi.fn()
    render(
      <Dialog open onOpenChange={close}>
        <DialogContent aria-describedby={undefined}>
          <DialogTitle>Edit</DialogTitle>
          <FormDate label="Day" value="" onChange={() => {}} />
        </DialogContent>
      </Dialog>
    )
    fireEvent.click(screen.getByLabelText("Day"))
    expect(screen.getByRole("grid")).toBeTruthy()
    fireEvent.keyDown(document.activeElement ?? document.body, {
      key: "Escape",
    })
    expect(screen.queryByRole("grid")).toBeNull()
    expect(close).not.toHaveBeenCalled()
  })
})

describe("FormFromTo", () => {
  function mountPair(kind: "date" | "time" | "datetime", a: string, b: string) {
    const seen = vi.fn()
    function Pair() {
      const [[from, to], set] = useState([a, b])
      return (
        <FormFromTo
          kind={kind}
          from={from}
          to={to}
          onChange={(x, y) => {
            seen(x, y)
            set([x, y])
          }}
        />
      )
    }
    render(<Pair />)
    return seen
  }
  it("moves the end with the start and says when it is before it", () => {
    const seen = mountPair("datetime", NIGHT, "2026-12-23T23:00:00Z")
    type(screen.getByLabelText("From"), "2026-12-24 08:00")
    expect(seen).toHaveBeenLastCalledWith(
      "2026-12-24T07:00:00.000Z",
      "2026-12-24T08:00:00.000Z"
    )
    type(screen.getByLabelText("To"), "07:00")
    const to = screen.getByLabelText<HTMLInputElement>("To")
    expect(screen.getByText("Ends before it starts.")).toBeTruthy()
    expect(to.validity.customError).toBe(true)
  })
  it("keeps the end of an hour range", () => {
    const seen = mountPair("time", "08:00", "17:00")
    type(screen.getByLabelText("From"), "9")
    expect(seen).toHaveBeenLastCalledWith("09:00", "17:00")
  })
})

it("leaves no native date or time field in the app", () => {
  // They follow the browser's language, not the person's Date & time settings.
  // Use DatePicker, TimePicker or DateTimePicker (docs/design/visual-language.md).
  const native = /\btype=\{?["'](?:date|time|datetime-local|month|week)["']/
  const found = (readdirSync("src", { recursive: true }) as string[]).filter(
    (f) =>
      /\.tsx$/.test(f) &&
      !f.endsWith(".test.tsx") &&
      native.test(readFileSync(`src/${f}`, "utf8"))
  )
  expect(found).toEqual([])
})
