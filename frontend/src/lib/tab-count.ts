/** A tab's count with what a scan found there beside it: "2", "2 · 5 found" or
 * "5 found"; empty when there is nothing to say. */
export function countText({
  count,
  found,
}: {
  count?: number | string | null
  found?: number
}): string {
  if (!found) return count == null ? "" : String(count)
  const text = `${found.toLocaleString()} found`
  return count ? `${count} · ${text}` : text
}
