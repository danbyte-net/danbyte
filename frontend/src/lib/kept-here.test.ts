// @vitest-environment jsdom
import { beforeEach, expect, it, vi } from "vitest"

import { readKept, keptFor, signedOut, writeKept } from "./kept-here"
import { putFormDraft, readFormDraft } from "./form-draft"
import { putDraft, readDraft } from "@/components/blueprints/draft"
import { workIn, workingSet } from "./change-set"

/** The page loads again: the storage stays, the memory doesn't. */
const load = (user?: number, tenant?: string) => {
  const kept = { ...sessionStorage }
  signedOut()
  Object.entries(kept).forEach(([k, v]) => sessionStorage.setItem(k, v))
  keptFor(user, tenant)
}
const fillTab = () => {
  putFormDraft("device:1", { name: "sw1" })
  putDraft({ name: "Office", description: "", body: "x" })
  workIn({ id: "s", name: "Office move" })
}
const tab = () => [
  readFormDraft("device:1") !== null,
  readDraft() !== null,
  sessionStorage.getItem("danbyte-change-set") !== null,
]

beforeEach(() => {
  signedOut()
  localStorage.clear()
  sessionStorage.clear()
})

it("keeps things for one person in one tenant", () => {
  load(1, "a")
  writeKept("k", { name: "sw1" })
  for (const [user, tenant] of [
    [1, "b"],
    [2, "a"],
  ] as const) {
    load(user, tenant)
    expect(readKept("k")).toBeNull()
  }
  load(1, "a")
  expect(readKept("k")).toEqual({ name: "sw1" })
  writeKept("k", null)
  expect(localStorage.length).toBe(0)
})

it("keeps nothing before it knows for whom", () => {
  writeKept("k", "x")
  load(1)
  writeKept("k", "x")
  expect(localStorage.length).toBe(0)
  expect(readKept("k")).toBeNull()
})

it("stays with the tenant the page was loaded in", () => {
  load(1, "a")
  keptFor(1, "b") // another tab switched
  writeKept("k", "x")
  expect(localStorage.getItem("k:1:a")).toBe('"x"')
})

it("does not leave an old copy when the new one doesn't fit", () => {
  load(1, "a")
  writeKept("k", "old")
  const full = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("full")
  })
  writeKept("k", "new")
  full.mockRestore()
  expect(readKept("k")).toBeNull()
})

it("keeps the tab over a reload, and empties it for anybody else", () => {
  load(1, "a")
  fillTab()
  load(1, "a")
  expect(tab()).toEqual([true, true, true])
  load(1, "b")
  expect(tab()).toEqual([false, false, false])
  fillTab()
  load(2, "b")
  expect(tab()).toEqual([false, false, false])
  expect(workingSet()).toBeNull()
})

it("empties the tab at a sign-out, and when another person signs in after a session ended", () => {
  keptFor(1, "a")
  fillTab()
  signedOut()
  expect(tab()).toEqual([false, false, false])
  expect(workingSet()).toBeNull()
  keptFor(1, "a")
  fillTab()
  keptFor() // nobody is signed in: the same person may come back
  expect(tab()).toEqual([true, true, true])
  keptFor(2, "a")
  expect(tab()).toEqual([false, false, false])
  expect(workingSet()).toBeNull()
})

it("drops what everybody shared, and keeps the settings", () => {
  localStorage.setItem("danbyte-search-recent-hits", "[1]")
  localStorage.setItem("danbyte-dashboard-widgets", "{}")
  localStorage.setItem("danbyte.connect.username.d1", "admin")
  localStorage.setItem("danbyte.connect.username.d1:1:a", '"mine"')
  localStorage.setItem(
    "object-report:device",
    JSON.stringify({ paper: "a4", coverProject: "Harbour" })
  )
  localStorage.setItem(
    "danbyte-topology-display",
    JSON.stringify({ direction: "LR", roleOrder: ["Core"] })
  )
  localStorage.setItem("danbyte-theme", "dark")
  localStorage.setItem("danbyte-topology-map", "{}")
  load(1, "a")
  expect({ ...localStorage }).toEqual({
    "danbyte.connect.username.d1:1:a": '"mine"',
    "object-report:device": '{"paper":"a4"}',
    "danbyte-topology-display": '{"direction":"LR"}',
    "danbyte-theme": "dark",
    "danbyte-topology-map": "{}",
  })
})
