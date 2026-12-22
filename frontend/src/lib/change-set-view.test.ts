// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react"
import { afterEach, beforeEach, expect, test } from "vitest"

import {
  lookAt,
  newPage,
  setMade,
  showLiveData,
  useViewState,
  whyOutside,
  whyPageOutside,
  whyWrite,
  workIn,
} from "@/lib/change-set"
import {
  assertLiveFile,
  changeSetFor,
  noteView,
  savedName,
  viewFor,
} from "@/lib/change-set-request"

const SET = { id: "11111111-1111-4111-8111-111111111111", name: "Utrecht" }
const NEW = "22222222-2222-4222-8222-222222222222"

beforeEach(() => window.history.replaceState(null, "", "/sites"))
afterEach(() => {
  lookAt(null)
  workIn(null)
})

test("live, a request names no set", () => {
  expect(viewFor("/api/sites/", false)).toBeNull()
  expect(() => assertLiveFile()).not.toThrow()
})

test("working in a set, the pages show it until live data is asked for", () => {
  workIn(SET)
  expect(viewFor("/api/sites/", false)).toBe(SET.id)
  expect(changeSetFor("/api/sites/", false)).toBeNull()
  expect(changeSetFor("/api/sites/", true)).toBe(SET.id)
  showLiveData(true)
  expect(viewFor("/api/sites/", false)).toBeNull()
  // What is saved still goes into the set.
  expect(changeSetFor("/api/sites/", true)).toBe(SET.id)
})

test("a new object's page is read with the set, its form as a form", () => {
  workIn(SET)
  setMade(SET.id, { [NEW]: "c" })
  expect(viewFor(`/api/sites/${NEW}/`, false)).toBe(SET.id)
  expect(changeSetFor(`/api/sites/${NEW}/`, false)).toBeNull()
  window.history.replaceState(null, "", `/sites/${NEW}/edit`)
  expect(viewFor(`/api/sites/${NEW}/`, false)).toBeNull()
  expect(changeSetFor(`/api/sites/${NEW}/`, false)).toBe(SET.id)
})

test("only looking, nothing saves and no file is made", () => {
  lookAt(SET)
  expect(viewFor("/api/sites/", true)).toBe(SET.id)
  expect(changeSetFor("/api/sites/", true)).toBeNull()
  for (const why of [
    whyWrite("POST /api/sites/"),
    whyOutside("api.site"),
    whyPageOutside("/sites/new"),
  ])
    expect(why).toMatch(/only looking/)
  expect(whyWrite("POST /api/change-sets/{}/approve/")).toBeNull()
  expect(() => assertLiveFile()).toThrow(/live data/)
})

test("a file made of the page is named as not live", () => {
  expect(savedName("map.png")).toBe("map.png")
  lookAt(SET)
  expect(savedName("map.png")).toBe("not-live-Utrecht-map.png")
})

test("every file the browser saves goes through that name", () => {
  const source = import.meta.glob("/src/**/*.{ts,tsx}", {
    eager: true,
    query: "?raw",
    import: "default",
  })
  const bare = Object.entries(source as Record<string, string>).filter(
    ([path, text]) =>
      !path.includes(".test.") && /\.download = (?!savedName\(|"")/.test(text)
  )
  expect(bare.map(([path]) => path)).toEqual([])
})

test("an answer that is live, or behind, is noted for this page", () => {
  lookAt(SET)
  const { result } = renderHook(() => useViewState())
  act(() => noteView("live"))
  expect(result.current).toEqual({ partLive: true, behind: false })
  act(() => newPage())
  act(() => noteView(`${SET.id}; reviewed`))
  expect(result.current).toEqual({ partLive: false, behind: true })
  // Of a set the pages no longer show.
  act(() => noteView(`${NEW}; now`))
  expect(result.current.behind).toBe(true)
  act(() => noteView(`${SET.id}; now`))
  expect(result.current.behind).toBe(false)
})
