import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Station } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { StationForm } from "@/components/station-form"

export const Route = createFileRoute("/stations/$id_/edit")({
  component: EditPage,
})

function EditPage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["station", id],
    queryFn: () => api<Station>(`/api/stations/${id}/`),
  })
  const back = () => nav({ to: "/stations/$id", params: { id } })
  return (
    <EditPageShell
      crumbs={[
        { label: "Stations", to: "/stations" },
        { label: q.data?.name ?? "…" },
        { label: "Edit" },
      ]}
      title="Edit station"
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && <StationForm item={q.data} onSaved={back} onCancel={back} />}
    </EditPageShell>
  )
}
