import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Blueprint } from "@/lib/api"
import { BlueprintForm } from "@/components/blueprints/blueprint-form"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/blueprints/$id_/edit")({
  component: EditBlueprintPage,
})

function EditBlueprintPage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["blueprint", id],
    queryFn: () => api<Blueprint>(`/api/blueprints/${id}/`),
  })
  const back = () => nav({ to: "/blueprints/$id", params: { id } })
  return (
    <EditPageShell
      crumbs={[
        { label: "Blueprints", to: "/blueprints" },
        q.data
          ? { label: q.data.name, to: "/blueprints/$id", params: { id } }
          : { label: "…" },
        { label: "Edit" },
      ]}
      title={q.data ? `Edit ${q.data.name}` : "Edit blueprint"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <BlueprintForm blueprint={q.data} onSaved={back} onCancel={back} />
      )}
    </EditPageShell>
  )
}
