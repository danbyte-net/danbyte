// @vitest-environment jsdom
import { beforeEach, expect, it } from "vitest"

import { recentsOf } from "./search-recents"

const hit = (title: string) => ({
  type: "device",
  type_label: "Devices",
  title,
  subtitle: "",
  url: `/devices/${title}`,
})

beforeEach(() => localStorage.clear())

it("keeps recents apart by tenant and by person", () => {
  recentsOf(1, "a").rememberHit(hit("sw1"))
  recentsOf(1, "a").rememberQuery(" sw ")
  recentsOf(1, "b").rememberHit(hit("sw2"))
  const seen = (user: number, tenant: string) => {
    const r = recentsOf(user, tenant)
    return [r.hits().map((h) => h.title), r.queries().map((x) => x.q)]
  }
  expect(seen(1, "a")).toEqual([["sw1"], ["sw"]])
  expect(seen(1, "b")).toEqual([["sw2"], []])
  expect(seen(2, "a")).toEqual([[], []])
})

it("keeps nothing without a tenant", () => {
  recentsOf(1).rememberQuery("sw")
  recentsOf().rememberHit(hit("sw1"))
  expect(localStorage.length).toBe(0)
  expect(recentsOf(1).queries()).toEqual([])
})

it("puts the last one first, once, and keeps eight", () => {
  const r = recentsOf(1, "a")
  for (const n of "123456789") r.rememberQuery(n)
  r.rememberQuery("5")
  expect(r.queries().map((x) => x.q)).toEqual([..."59876432"])
})
