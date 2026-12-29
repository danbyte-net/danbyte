// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  addTypes,
  browserReaches,
  fetchPackZip,
  handOverLibrary,
  libraryUrl,
  reachableLibrary,
} from "./library-browser"

// The device library through the browser, for a server without internet: only
// the library's own files are asked for, the library learns nothing, and one
// file that can't be read doesn't stop the others.

const CATALOG = "https://lib.example.com/device-library/packs.json"
const calls: { url: string; init?: RequestInit }[] = []
let files: Partial<Record<string, string>>

beforeEach(() => {
  calls.length = 0
  files = {}
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      calls.push({ url, init })
      const body = files[url]
      return Promise.resolve(
        body === undefined
          ? new Response("", { status: 404 })
          : Object.assign(
              new Response(body, {
                status: 200,
                headers: { "Content-Type": "application/json" },
              }),
              // Node's own Blob is not the one jsdom's FormData takes.
              { blob: () => Promise.resolve(new Blob([body])) }
            )
      )
    })
  )
})
afterEach(() => vi.unstubAllGlobals())

const outside = () => calls.filter((c) => c.url.startsWith("https://"))

describe("the library in the browser", () => {
  it("encodes file names", () => {
    expect(libraryUrl(CATALOG, "community/device-types/A B/x&y+z.yaml")).toBe(
      "https://lib.example.com/device-library/community/device-types/A%20B/x%26y%2Bz.yaml"
    )
  })

  it("asks without cookies or a referrer, and only over https", async () => {
    files[CATALOG] = "{}"
    expect(await browserReaches(CATALOG)).toBe(true)
    expect(calls[0].init).toEqual({
      credentials: "omit",
      referrerPolicy: "no-referrer",
    })
    expect(await browserReaches("https://lib.example.com/none.json")).toBe(
      false
    )
    calls.length = 0
    expect(await browserReaches("http://lib.example.com/packs.json")).toBe(
      false
    )
    expect(await browserReaches("")).toBe(false)
    expect(calls).toEqual([])
  })

  it("uses the second address when the first doesn't answer", async () => {
    const second = "https://second.example.com/lib/packs.json"
    expect(await reachableLibrary([CATALOG, second])).toBeNull()
    files[second] = "{}"
    expect(await reachableLibrary([CATALOG, second])).toBe(second)
    files[CATALOG] = "{}"
    calls.length = 0
    expect(await reachableLibrary([CATALOG, second])).toBe(CATALOG)
    expect(calls).toHaveLength(1)

    files["https://second.example.com/lib/packs/a%20b.zip"] = "zip"
    const pack = {
      url: "https://lib.example.com/device-library/packs/a%20b.zip",
      sha256: "",
    }
    expect((await fetchPackZip(pack, CATALOG, second)).name).toBe("a b.zip")
    await expect(fetchPackZip(pack, CATALOG, CATALOG)).rejects.toThrow("404")
  })

  it("hands over the three files, the community list only if there is one", async () => {
    const base = "https://lib.example.com/device-library/"
    files[CATALOG] = "{}"
    files[`${base}catalog.json`] = "{}"
    files["/api/model-packs/library/offer/"] = "{}"
    await handOverLibrary(CATALOG)
    const post = calls.find((c) => c.url.startsWith("/api/"))
    const body = post?.init?.body as FormData
    expect([...body.keys()].sort()).toEqual(["catalog", "packs"])
    delete files[`${base}catalog.json`]
    await expect(handOverLibrary(CATALOG)).rejects.toThrow("404")
  })

  it("refuses a pack that isn't the listed file", async () => {
    const url = "https://lib.example.com/device-library/packs/a-1.zip"
    files[url] = "zip"
    await expect(fetchPackZip({ url, sha256: "0".repeat(64) })).rejects.toThrow(
      "isn't the file"
    )
    expect((await fetchPackZip({ url, sha256: "" })).name).toBe("a-1.zip")
  })

  it("adds a few at a time and sends what it could read", async () => {
    const types = Array.from({ length: 7 }, (_, i) => ({
      id: `community/device-types/A/${i}.yaml`,
      file: `device-types/A/${i}.yaml`,
      model: `M${i}`,
      vendor: "A",
    }))
    for (const t of types.slice(1))
      files[libraryUrl(CATALOG, `community/${t.file}`)] = `model: ${t.model}`
    files["/api/model-packs/library/add/"] = JSON.stringify({
      results: [{ id: "x", name: "x", ok: true, error: null }],
    })
    const progress: number[] = []
    const out = await addTypes(types, {
      source: "browser",
      catalogUrl: CATALOG,
      stackPositions: false,
      images: false,
      onProgress: (n) => progress.push(n),
    })
    expect(out).toHaveLength(2)
    expect(progress).toEqual([5, 7])
    const sent = calls
      .filter((c) => c.url.startsWith("/api/"))
      .map((c) => JSON.parse(c.init?.body as string))
    expect(sent.map((b) => b.ids.length)).toEqual([5, 2])
    expect(Object.keys(sent[0].yaml)).toHaveLength(4)
    expect(outside()).toHaveLength(7)
  })

  it("doesn't fetch anything itself for the server's own list", async () => {
    files["/api/model-packs/library/add/"] = JSON.stringify({ results: [] })
    await addTypes([{ id: "a", file: "f", model: "m", vendor: "v" }], {
      source: "server",
      catalogUrl: CATALOG,
      stackPositions: false,
      images: true,
      onProgress: () => undefined,
    })
    expect(outside()).toEqual([])
  })
})
