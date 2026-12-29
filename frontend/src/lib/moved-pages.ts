/** Pages that moved. The router leads the old address to the new one; what is
 * kept by address (the menu layout, favorites) is read with this. */
const MOVED: [from: string, to: string][] = [
  ["/monitoring/on-call", "/on-call"],
  ["/monitoring/problems", "/problems"],
]

/** The address a saved one has today, with its query. */
export function currentUrl(url: string): string {
  for (const [from, to] of MOVED)
    if (url.startsWith(from) && /^([/?#]|$)/.test(url.slice(from.length)))
      return to + url.slice(from.length)
  return url
}
