// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"

import { Markdown } from "./markdown"

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children }: { to: string; children: string }) => (
    <a href={to}>{children}</a>
  ),
}))
vi.mock("@/lib/use-chat-catalog", () => ({ useChatCatalog: () => new Map() }))
afterEach(cleanup)

const id = "f193b9c3-803a-44be-87aa-927cbc2fa673"
const href = (url: string) => {
  render(<Markdown text={`See [here](${url}).`} />)
  return screen.getByText("here").getAttribute("href")
}

it("opens the page of an object here, whatever server is in front", () => {
  expect(href(`https://elsewhere.example/prefixes/${id}`)).toBe(
    `/prefixes/${id}`
  )
})

it("leaves every other link as it is", () => {
  const other = "https://elsewhere.example/docs/page"
  expect(href(other)).toBe(other)
})
