import { Link, useRouterState } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { objectForPath } from "@/lib/object-routes"
import { useWorkingSite } from "@/lib/use-working-site"
import type { SiteRef } from "@/lib/use-working-site"

/** "At Billund" beside the title of an object that is not at the working
 * site: its page opens all the same, the lists just don't hold it. */
export function ObjectSiteNote() {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const target = objectForPath(pathname)
  const { filtering, types } = useWorkingSite()
  const slug = target?.objectType.split(".")[1] ?? ""
  // A cable has two ends and its page names both.
  const ask = !!filtering && types.includes(slug) && slug !== "cable"
  const q = useQuery({
    queryKey: ["object-site", target?.objectType, target?.id],
    queryFn: () =>
      api<{ site: SiteRef | null }>(
        `/api/working-site/object/?type=${target!.objectType}&id=${target!.id}`
      ),
    enabled: ask && !!target,
    staleTime: 60_000,
  })
  const site = q.data?.site
  if (!ask || !site || site.id === filtering.id) return null
  return (
    <span className="whitespace-nowrap text-muted-foreground">
      At{" "}
      <Link
        to="/sites/$id"
        params={{ id: site.id }}
        className="underline-offset-2 hover:underline"
      >
        {site.name}
      </Link>
    </span>
  )
}
