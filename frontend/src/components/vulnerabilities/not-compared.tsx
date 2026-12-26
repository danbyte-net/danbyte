import { TriangleAlert } from "lucide-react"

import type { VulnNotCompared, VulnVersionScheme } from "@/lib/api"

// Records that were neither matched nor ruled out (#451): without this, an
// empty list would read as all clear.

/** What to do about it. */
function next(n: VulnNotCompared, scheme?: VulnVersionScheme): string {
  if (n.reason === "exact_only") return "Set the version scheme to Automatic."
  if (n.reason === "build") return "Check the mapped product."
  if (n.reason === "version")
    return scheme === "winbuild"
      ? "Enter the whole build, such as 10.0.26100.4652."
      : "Enter it as the maker writes it."
  return "Check them on the maker's page."
}

/** "2,296 records can't be compared with this version." and what to do. */
export function notComparedText(
  n: VulnNotCompared,
  scheme?: VulnVersionScheme
): string {
  const records = `${n.records.toLocaleString("en")} ${n.records === 1 ? "record" : "records"}`
  const what =
    n.reason === "version"
      ? (n.hosts ?? 1) === 1
        ? "Danbyte can't read this version."
        : `Danbyte can't read ${n.hosts} of the versions.`
      : n.reason === "build"
        ? `${records} ${n.records === 1 ? "is" : "are"} for another Windows build.`
        : `${records} can't be compared with this version.`
  return `${what} ${next(n, scheme)}`
}

/** A few among many are a remark; more than a tenth makes the answer
 * doubtful. */
export const isDoubtful = (n: VulnNotCompared) =>
  n.reason === "version" || n.records * 10 > n.candidates

export function NotCompared({
  value,
  scheme,
  name,
}: {
  value: VulnNotCompared
  scheme?: VulnVersionScheme
  /** The product, where the page has several. */
  name?: string
}) {
  const text = `${name ? `${name}: ` : ""}${notComparedText(value, scheme)}`
  if (!isDoubtful(value))
    return <span className="text-xs text-muted-foreground">{text}</span>
  return (
    <span className="flex items-start gap-1.5 text-xs">
      <TriangleAlert
        className="mt-px h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400"
        aria-label="Warning"
      />
      <span>{text}</span>
    </span>
  )
}
