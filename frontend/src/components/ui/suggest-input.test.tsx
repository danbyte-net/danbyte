// @vitest-environment jsdom
import { useState } from "react"
import { fireEvent, render, screen } from "@testing-library/react"
import { expect, test } from "vitest"

import { SuggestInput } from "./suggest-input"

function Example() {
  const [v, setV] = useState("")
  return <SuggestInput value={v} onChange={setV} suggestions={["1.2", "1.3"]} />
}

const type = (value: string) =>
  fireEvent.change(screen.getByRole("combobox"), { target: { value } })
const open = () =>
  screen.getByRole("combobox").getAttribute("aria-expanded") === "true"

test("the list closes when a listed value is typed in full", () => {
  render(<Example />)
  type("1.")
  expect(open()).toBe(true)
  type("1.2")
  expect(open()).toBe(false)
  fireEvent.click(screen.getByRole("combobox"))
  expect(open()).toBe(true)
})
