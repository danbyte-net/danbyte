// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { useEscapeLadder } from "./escape"
import type { EscapeSteps } from "./escape"
import { ViewControl } from "./view-control"

afterEach(() => {
  cleanup()
  document.body.innerHTML = ""
})

function Ladder(props: EscapeSteps) {
  useEscapeLadder(props)
  return null
}

const press = (el: Element = document.body) => {
  const e = new KeyboardEvent("keydown", {
    key: "Escape",
    bubbles: true,
    cancelable: true,
  })
  el.dispatchEvent(e)
  return e
}

function room() {
  const s = { cable: false, marked: true, focus: true }
  render(
    <Ladder
      first={() => s.cable && !(s.cable = false)}
      clear={() => s.marked && !(s.marked = false)}
      widen={() => s.focus && !(s.focus = false)}
    />
  )
  return s
}

const add = (html: string) => {
  const d = document.createElement("div")
  d.innerHTML = html
  document.body.append(d)
  return d.querySelector("input") ?? d
}

describe("the Escape ladder", () => {
  it("lets go of everything, then widens, one step a press", () => {
    const s = room()
    expect(press().defaultPrevented).toBe(true)
    expect(s).toMatchObject({ marked: false, focus: true })
    press()
    expect(s.focus).toBe(false)
    expect(press().defaultPrevented).toBe(false)
  })

  it("a cable being connected comes first", () => {
    const s = room()
    s.cable = true
    press()
    expect(s).toMatchObject({ cable: false, marked: true })
  })

  it("what holds the view ends alone, wherever the keyboard is", () => {
    const view = new ViewControl()
    const clear = vi.fn(() => true)
    const page = vi.fn()
    const Held = () => {
      useEscapeLadder({ clear }, view)
      return null
    }
    render(<Held />)
    window.addEventListener("keydown", page)
    view.letGo = () => (view.letGo = null)
    const field = add("<input type=number>")
    press(field)
    expect(view.letGo).toBeNull()
    expect(clear).not.toHaveBeenCalled()
    expect(page).not.toHaveBeenCalled()
    press()
    expect(clear).toHaveBeenCalledOnce()
    window.removeEventListener("keydown", page)
  })

  it("works from a search field, and leaves it", () => {
    const s = room()
    const field = add('<input role="combobox" aria-expanded="false">')
    ;(field as HTMLElement).focus()
    press(field)
    expect(s.marked).toBe(false)
    expect(document.activeElement).toBe(document.body)
  })

  it("an open list, menu or dialog closes first", () => {
    const s = room()
    press(add('<input role="combobox" aria-expanded="true">'))
    add('<div role="menu" data-state="open"></div>')
    press()
    expect(s.marked).toBe(true)
  })

  it("not a tooltip, nor the card of what is selected", () => {
    const s = room()
    add('<div role="tooltip" data-state="open"></div>')
    add('<div role="dialog" data-state="open" data-selection-card></div>')
    press()
    expect(s.marked).toBe(false)
  })

  it("leaves other fields alone", () => {
    const s = room()
    press(add("<input>"))
    expect(s.marked).toBe(true)
  })

  it("two parts of a view clear in one press, without widening", () => {
    const clear = vi.fn(() => true)
    const s = room()
    s.marked = false
    render(<Ladder clear={clear} />)
    cleanup()
    render(
      <>
        <Ladder clear={clear} />
        <Ladder clear={() => false} widen={() => !(s.focus = false)} />
      </>
    )
    press()
    expect(clear).toHaveBeenCalledOnce()
    expect(s.focus).toBe(true)
  })
})
