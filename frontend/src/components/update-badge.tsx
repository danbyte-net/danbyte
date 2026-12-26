import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { toSetting } from "@/lib/settings-catalog"
import { api, type SystemUpdates } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"

/** Top-bar "Update available" badge (#25). Only shown to users who can manage
 * updates (the /api/system/updates check is `users.manage`-gated anyway), and
 * hidden when an admin turns the badge off. Links to the Updates page. Uses the
 * same blue badge as that page. Read once per session (#478): the server
 * answers from a cached release list, refreshed in the background. */
export function UpdateBadge() {
  const { canManageDeployment } = useMe()
  const q = useQuery({
    queryKey: ["system-updates"],
    queryFn: () => api<SystemUpdates>("/api/system/updates/"),
    enabled: canManageDeployment,
    staleTime: Infinity,
    // A cold server cache answers "checking"; ask again until it has a list.
    refetchInterval: (query) => (query.state.data?.checking ? 30_000 : false),
    retry: false,
  })
  const d = q.data
  if (!canManageDeployment || !d?.update_available || d.badge_hidden)
    return null
  const security = !!d.advisories?.length
  return (
    <Link
      {...toSetting("install.releases")}
      title={`Update available - you're on ${d.current.version}`}
    >
      {security ? (
        <Badge variant="destructive">Security update</Badge>
      ) : (
        <Badge className="bg-primary text-primary-foreground hover:bg-primary/90">
          Update available
        </Badge>
      )}
    </Link>
  )
}
