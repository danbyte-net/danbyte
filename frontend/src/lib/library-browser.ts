import { api } from "@/lib/api"
import type { LibraryAddResult, LibraryOffer, LibrarySource } from "@/lib/api"

/**
 * The device library read by the browser, for a server that can't reach it
 * (docs/dcim/model-packs.md#without-internet): the browser fetches the
 * library's own files and hands them to Danbyte, which reads them exactly as
 * it reads its own copy.
 *
 * The library is told nothing: no cookies, no referrer, no custom header.
 * The page's Content-Security-Policy must allow its host in connect-src (the
 * shipped nginx template does); without that the fetch fails like any other.
 */

async function get(url: string): Promise<Response> {
  const r = await fetch(url, {
    credentials: "omit",
    referrerPolicy: "no-referrer",
  })
  if (!r.ok) throw new Error(`The library answered ${r.status}.`)
  return r
}

/** A file's URL from its path in the library: names hold spaces, & and +. */
export function libraryUrl(catalogUrl: string, path: string): string {
  return new URL(path.split("/").map(encodeURIComponent).join("/"), catalogUrl)
    .href
}

/** Whether this browser reaches the library. */
export async function browserReaches(catalogUrl: string): Promise<boolean> {
  if (!catalogUrl.startsWith("https://")) return false
  try {
    await get(catalogUrl)
    return true
  } catch {
    return false
  }
}

/** The first of the library's addresses this browser reaches, or null. */
export async function reachableLibrary(
  catalogUrls: string[]
): Promise<string | null> {
  for (const url of catalogUrls) if (await browserReaches(url)) return url
  return null
}

/** Read the library here and hand it to Danbyte. */
export async function handOverLibrary(
  catalogUrl: string
): Promise<LibraryOffer> {
  const body = new FormData()
  const put = async (name: string, url: string, optional = false) => {
    try {
      body.append(name, await (await get(url)).blob(), `${name}.json`)
    } catch (e) {
      if (!optional) throw e
    }
  }
  await Promise.all([
    put("packs", catalogUrl),
    put("catalog", libraryUrl(catalogUrl, "catalog.json")),
    // An older library or a mirror may not have it: the packs still list.
    put("community", libraryUrl(catalogUrl, "community.json"), true),
  ])
  return api<LibraryOffer>("/api/model-packs/library/offer/", {
    method: "POST",
    body,
  })
}

/** A pack's zip, fetched here to be uploaded. Throws when it isn't the file
 * the library lists. `from` is the address in the pack's URL, `to` the one
 * this browser reaches. */
export async function fetchPackZip(
  pack: { url: string; sha256: string },
  from = "",
  to = from
): Promise<File> {
  const base = from && new URL(".", from).href
  const url =
    base && to && pack.url.startsWith(base)
      ? new URL(".", to).href + pack.url.slice(base.length)
      : pack.url
  const data = await (await get(url)).arrayBuffer()
  // Only a page served over https (or localhost) can hash.
  const subtle = globalThis.crypto.subtle as SubtleCrypto | undefined
  if (pack.sha256 && subtle) {
    const digest = new Uint8Array(await subtle.digest("SHA-256", data))
    const hex = [...digest].map((b) => b.toString(16).padStart(2, "0")).join("")
    if (hex !== pack.sha256)
      throw new Error("The download isn't the file the library lists.")
  }
  const name = decodeURIComponent(pack.url.split("/").pop() ?? "pack.zip")
  return new File([data], name, { type: "application/zip" })
}

/** Types one request adds: few enough to finish well inside its timeout. */
const TYPES_PER_CALL = 5

export interface AddOptions {
  source: LibrarySource
  catalogUrl: string
  stackPositions: boolean
  images: boolean
  onProgress: (done: number) => void
}

/** Add community types a few at a time; one outcome per type. */
export async function addTypes(
  types: { id: string; file: string; model: string; vendor: string }[],
  opts: AddOptions
): Promise<LibraryAddResult[]> {
  const out: LibraryAddResult[] = []
  for (let i = 0; i < types.length; i += TYPES_PER_CALL) {
    const some = types.slice(i, i + TYPES_PER_CALL)
    const yaml: Record<string, string> = {}
    if (opts.source === "browser")
      await Promise.all(
        some.map(async (t) => {
          try {
            const url = libraryUrl(opts.catalogUrl, `community/${t.file}`)
            yaml[t.id] = await (await get(url)).text()
          } catch {
            // The server answers for the one it got no text for.
          }
        })
      )
    try {
      const r = await api<{ results: LibraryAddResult[] }>(
        "/api/model-packs/library/add/",
        {
          method: "POST",
          body: JSON.stringify({
            ids: some.map((t) => t.id),
            source: opts.source,
            stack_positions: opts.stackPositions,
            images: opts.images,
            ...(opts.source === "browser" ? { yaml } : {}),
          }),
        }
      )
      out.push(...r.results)
    } catch (e) {
      // Nothing was added yet: the whole request's own error.
      if (out.length === 0) throw e
      out.push(
        ...types.slice(i).map((t) => ({
          id: t.id,
          name: t.model,
          vendor: t.vendor,
          ok: false,
          error: "Not tried: the server stopped answering.",
        }))
      )
      break
    }
    opts.onProgress(Math.min(i + TYPES_PER_CALL, types.length))
  }
  return out
}
