// @vitest-environment jsdom
import { useState } from "react"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"
import { Cloud, CloudOff, Sun } from "lucide-react"

import { ChoiceCards, MultiChoiceCards } from "./choice-card"

// Choice cards are radios (arrow keys move and pick) or checkboxes.

afterEach(cleanup)

const MODES = [
  { value: "online", label: "Online", icon: Cloud },
  { value: "offline", label: "Offline", icon: CloudOff },
] as const

function Radio() {
  const [v, setV] = useState<"online" | "offline">("online")
  return (
    <ChoiceCards label="Mode" choices={[...MODES]} value={v} onChange={setV} />
  )
}

describe("ChoiceCards", () => {
  it("is a radio group with one tab stop, moved by arrow keys", () => {
    render(<Radio />)
    const [on, off] = screen.getAllByRole("radio")
    expect(on.getAttribute("aria-checked")).toBe("true")
    expect(on.tabIndex).toBe(0)
    expect(off.tabIndex).toBe(-1)
    fireEvent.keyDown(on, { key: "ArrowRight" })
    expect(off.getAttribute("aria-checked")).toBe("true")
    expect(document.activeElement).toBe(off)
    fireEvent.keyDown(off, { key: "ArrowDown" })
    expect(on.getAttribute("aria-checked")).toBe("true")
  })
})

describe("MultiChoiceCards", () => {
  it("toggles each card on its own", () => {
    function Multi() {
      const [v, setV] = useState<string[]>([])
      return (
        <MultiChoiceCards
          label="Use"
          choices={[
            { value: "a", label: "A", icon: Sun },
            { value: "b", label: "B", icon: Sun },
          ]}
          value={v}
          onChange={setV}
        />
      )
    }
    render(<Multi />)
    const [a, b] = screen.getAllByRole("checkbox")
    fireEvent.click(a)
    fireEvent.click(b)
    fireEvent.click(a)
    expect(a.getAttribute("aria-checked")).toBe("false")
    expect(b.getAttribute("aria-checked")).toBe("true")
  })
})
