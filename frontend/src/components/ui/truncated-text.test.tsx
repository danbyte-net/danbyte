// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { TruncatedText } from "./truncated-text"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("TruncatedText", () => {
  it("keeps its tooltip when the element it replaced reports no size", () => {
    const seen: { el: Element; tell: () => void }[] = []
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(private tell: () => void) {}
        observe(el: Element) {
          seen.push({ el, tell: this.tell })
        }
        unobserve() {}
        disconnect() {}
      }
    )
    const width = (inPage: number) =>
      function (this: Element) {
        return this.isConnected ? inPage : 0
      }
    vi.spyOn(Element.prototype, "scrollWidth", "get").mockImplementation(
      width(200)
    )
    vi.spyOn(Element.prototype, "clientWidth", "get").mockImplementation(
      width(100)
    )
    render(<TruncatedText>Nordic Rail Infrastructure</TruncatedText>)
    const text = () => screen.getByText("Nordic Rail Infrastructure")
    expect(text().dataset.slot).toBe("tooltip-trigger")
    act(() => seen.filter((s) => !s.el.isConnected).forEach((s) => s.tell()))
    expect(text().dataset.slot).toBe("tooltip-trigger")
    // And the one on the page is the one watched.
    expect(seen.at(-1)!.el).toBe(text())
  })
})
