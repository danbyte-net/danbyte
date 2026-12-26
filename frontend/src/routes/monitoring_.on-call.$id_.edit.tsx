import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { OnCallTeam } from "@/lib/oncall"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { OnCallTeamForm } from "@/components/oncall/team-form"
import { onCallKey } from "@/components/oncall/use-oncall"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/monitoring_/on-call/$id_/edit")({
  component: EditOnCallTeamPage,
})

function EditOnCallTeamPage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: onCallKey("team", id),
    queryFn: () => api<OnCallTeam>(`/api/oncall/teams/${id}/`),
  })
  const back = () => nav({ to: "/monitoring/on-call/$id", params: { id } })
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "On-call", to: "/monitoring/on-call" },
        {
          label: q.data?.name ?? "…",
          to: "/monitoring/on-call/$id",
          params: { id },
        },
        { label: "Edit" },
      ]}
      title={q.data?.name ?? "Edit team"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <OnCallTeamForm team={q.data} onSaved={back} onCancel={back} />
      )}
    </EditPageShell>
  )
}
