import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"

// A page that lists the tabs its address may name must list every tab it
// draws: a click on one left out falls back to the Overview.
const DIR = join(process.cwd(), "src/routes")
const quoted = (s: string) => [...s.matchAll(/"([^"]+)"/g)].map((m) => m[1])

const pages = readdirSync(DIR)
  .filter((f) => f.endsWith(".tsx") && !f.includes(".test."))
  .flatMap((file) => {
    const src = readFileSync(join(DIR, file), "utf8")
    const name = /useUrlTab<[^>]*>\(\s*"[^"]*",\s*"tab",\s*(\w+)\s*[,)]/.exec(
      src
    )?.[1]
    const list =
      name && new RegExp(`const ${name}\\b[^=]*=\\s*\\[([^\\]]*)\\]`).exec(src)
    const drawn = [...src.matchAll(/<DetailTab\b[^>]*?value="([^"]+)"/g)]
    return list && drawn.length
      ? [{ file, allowed: quoted(list[1]), drawn: drawn.map((m) => m[1]) }]
      : []
  })

describe("the tabs a page allows in its address", () => {
  it("finds the pages", () => {
    expect(pages.map((p) => p.file)).toContain("device-types.$id.tsx")
    expect(pages.length).toBeGreaterThan(5)
  })
  it.each(pages)("$file lists every tab it draws", ({ allowed, drawn }) => {
    expect(drawn.filter((t) => !allowed.includes(t))).toEqual([])
  })
})
