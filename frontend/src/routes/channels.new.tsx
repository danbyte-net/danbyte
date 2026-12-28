import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { ChannelForm } from "@/components/monitoring/channel-form"

export const Route = createFileRoute("/channels/new")({
  // `team`: an email channel for this on-call team, and back to its page.
  validateSearch: (s: Record<string, unknown>): { team?: string } =>
    typeof s.team === "string" ? { team: s.team } : {},
  component: NewChannelPage,
})

function NewChannelPage() {
  const nav = useNavigate()
  const { team } = Route.useSearch()
  const back = () =>
    team
      ? nav({ to: "/on-call/$id", params: { id: team } })
      : nav({
          to: "/alerts",
          search: {
            tab: "channels",
            state: "firing",
            severity: "all",
            ack: "all",
            q: "",
            site: "all",
          },
        })
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Alerts", to: "/alerts" }, { label: "New channel" }]}
      title="New notification channel"
      subtitle="Where alerts are delivered."
    >
      <ChannelForm teamId={team} onSaved={back} onCancel={back} />
    </EditPageShell>
  )
}
