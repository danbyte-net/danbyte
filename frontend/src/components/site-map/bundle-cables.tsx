import type { SiteMapCable, SiteMapCableBundle } from "@/lib/api"
import { cn } from "@/lib/utils"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { useBundleCables } from "./use-map-lines"

export const bundleTitle = (b: SiteMapCableBundle) =>
  b.a.site_id === b.z.site_id
    ? `${b.count.toLocaleString()} cables in ${b.a.name}`
    : `${b.count.toLocaleString()} cables, ${b.a.name} ↔ ${b.z.name}`

const byLabel = (cables: SiteMapCable[]) =>
  [...cables].sort((a, b) =>
    a.label.localeCompare(b.label, undefined, { numeric: true })
  )

/** The cables of a line that stands for many. Click one to follow it. */
export function BundleCables({
  bundle,
  onPick,
  className,
}: {
  bundle: SiteMapCableBundle
  onPick: (cableId: string) => void
  className?: string
}) {
  const q = useBundleCables(bundle)
  if (q.isLoading) return <Loading className="min-h-16" />
  if (!q.data) return <QueryError error={q.error} />
  return (
    <ul className={cn("-mx-1 overflow-y-auto", className)}>
      {byLabel(q.data.cables).map((c) => (
        <li key={c.id}>
          <button
            type="button"
            onClick={() => onPick(c.id)}
            className="w-full cursor-pointer rounded-md px-1 py-1 text-left text-[12px] hover:bg-muted"
          >
            <span className="block truncate font-mono font-medium">
              {c.label}
            </span>
            <span className="block truncate text-muted-foreground">
              {c.a.device_name}:{c.a.port} ↔ {c.z.device_name}:{c.z.port}
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}
