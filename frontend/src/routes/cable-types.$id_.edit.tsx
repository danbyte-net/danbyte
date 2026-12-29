import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { CableType } from "@/lib/api"
import { CableTypeForm } from "@/components/cable-type-form"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/cable-types/$id_/edit")({
  component: EditCableTypePage,
})

function EditCableTypePage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["cable-type", id],
    queryFn: () => api<CableType>(`/api/cable-types/${id}/`),
  })
  const back = () => nav({ to: "/cable-types/$id", params: { id } })
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Cable types", to: "/cable-types" },
        q.data
          ? { label: q.data.name, to: "/cable-types/$id", params: { id } }
          : { label: "…" },
        { label: "Edit" },
      ]}
      title={q.data ? `Edit ${q.data.name}` : "Edit cable type"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <CableTypeForm cableType={q.data} onSaved={back} onCancel={back} />
      )}
    </EditPageShell>
  )
}
