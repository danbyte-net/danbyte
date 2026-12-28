import { Link } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import type { NotificationChannel } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import { dash } from "@/components/cells/dash"
import { KIND_LABEL } from "@/components/monitoring/channels-list"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

/** The channels that name this team, and the way to a new one. */
export function TeamChannels({ teamId }: { teamId: string }) {
  const { canDo } = useMe()
  const canEdit = canDo("notificationchannel", "change")
  const q = useQuery({
    queryKey: ["channels"],
    queryFn: () => apiAll<NotificationChannel>("/api/monitoring/channels/"),
  })
  if (!q.data) return dash
  const channels = q.data.results.filter((c) =>
    c.oncall_teams?.some((t) => t.id === teamId)
  )
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {channels.length === 0 && "None"}
      {channels.map((c) => (
        <span key={c.id} className="inline-flex items-center gap-1.5">
          {canEdit ? (
            <Link
              to="/channels/$id/edit"
              params={{ id: c.id }}
              className="link"
            >
              {c.name}
            </Link>
          ) : (
            c.name
          )}
          <span className="text-muted-foreground">{KIND_LABEL[c.kind]}</span>
          {!c.enabled && <Badge variant="outline">off</Badge>}
        </span>
      ))}
      {canDo("notificationchannel", "add") && (
        <Button size="xs" variant="outline" asChild>
          <Link to="/channels/new" search={{ team: teamId }}>
            Add channel
          </Link>
        </Button>
      )}
    </span>
  )
}
