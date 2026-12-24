import { readFileSync } from "node:fs"
import { describe, expect, it } from "vitest"

// #607: a grid without columns of its own grows as wide as what is in it, and
// takes the page along. On a phone these have one that may shrink.
const read = (path: string) =>
  readFileSync(new URL(path, import.meta.url), "utf8")
const SHRINKS = /[ "](max-md:)?grid-cols-\[minmax\(0,1fr\)/g

describe("pages that fit a phone", () => {
  it.each([
    ["a station", "./stations.$id.tsx", 2],
    ["a deployment", "./blueprint-deployments.$id.tsx", 1],
    ["the blueprint builder", "../components/blueprints/builder.tsx", 2],
  ])("%s", (_page, path, times) => {
    expect(read(path).match(SHRINKS)?.length).toBe(times)
  })
})
