import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { CableTray } from "@/lib/api"
import { CableTrayForm } from "@/components/cable-tray-form"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/cable-trays/$id_/edit")({
  component: EditCableTrayPage,
})

function EditCableTrayPage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["cable-tray", id],
    queryFn: () => api<CableTray>(`/api/floor-plan-trays/${id}/`),
  })
  const back = () => nav({ to: "/cable-trays/$id", params: { id } })
  const name = q.data?.name || "Tray"
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Cable trays", to: "/cable-trays" },
        q.data
          ? { label: name, to: "/cable-trays/$id", params: { id } }
          : { label: "…" },
        { label: "Edit" },
      ]}
      title={q.data ? `Edit ${name}` : "Edit cable tray"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <CableTrayForm
          key={q.data.updated_at}
          tray={q.data}
          onSaved={back}
          onCancel={back}
        />
      )}
    </EditPageShell>
  )
}
