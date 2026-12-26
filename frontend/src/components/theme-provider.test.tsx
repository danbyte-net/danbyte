// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { ThemeProvider, useTheme } from "./theme-provider"

beforeEach(() => {
  localStorage.clear()
  document.documentElement.className = ""
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
})
afterEach(cleanup)

const hook = () => renderHook(useTheme, { wrapper: ThemeProvider })
const dark = () => document.documentElement.classList.contains("dark")

it("follows the default until a theme is picked here", () => {
  const { result } = hook()
  expect(result.current.mode).toBe("system")
  act(() => result.current.setDefaultMode("dark"))
  expect(dark()).toBe(true)
  // The default is not a pick: another default still counts.
  expect(localStorage.getItem("danbyte-theme")).toBeNull()
  act(() => result.current.setDefaultMode("light"))
  expect(dark()).toBe(false)
  act(() => result.current.toggleTheme())
  act(() => result.current.setDefaultMode("light"))
  expect(dark()).toBe(true)
  expect(localStorage.getItem("danbyte-theme")).toBe("dark")
})

it("starts with the default seen on the last visit", () => {
  localStorage.setItem("danbyte-theme-default", "dark")
  expect(hook().result.current.mode).toBe("dark")
  expect(dark()).toBe(true)
})
