import { describe, expect, it } from "vitest"

import { monitoringSearch } from "./monitoring-nav"
import { parseSearch, stringifySearch } from "./search-params"
import { decodeText } from "./url-filters"

describe("a search text in the address", () => {
  it("keeps what was typed", () => {
    for (const text of ["10.60", "10.0", "1e5", "007", "12345678901234567890"])
      expect(parseSearch(`?q=${text}`)).toEqual({ q: text })
  })

  it("reads back what it writes", () => {
    for (const q of [
      "10.60",
      "10",
      "true",
      "null",
      '{"a":1}',
      "a b&c",
      10,
      true,
    ])
      expect(parseSearch(stringifySearch({ q }))).toEqual({ q })
  })

  it("still reads numbers, booleans and lists", () => {
    expect(parseSearch('?page=2&all=true&ids=["a"]')).toEqual({
      page: 2,
      all: true,
      ids: ["a"],
    })
  })

  it("is searched for when it is a whole number too", () => {
    expect(decodeText((parseSearch("?q=10") as { q: unknown }).q)).toBe("10")
    expect(monitoringSearch([])(parseSearch("?q=10&port=443"))).toEqual({
      q: "10",
      port: "443",
    })
  })
})
