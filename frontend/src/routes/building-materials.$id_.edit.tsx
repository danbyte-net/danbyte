import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { BuildingMaterial } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { BuildingMaterialForm } from "@/components/building-material-form"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/building-materials/$id_/edit")({
  component: EditBuildingMaterialPage,
})

function EditBuildingMaterialPage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["building-material", id],
    queryFn: () => api<BuildingMaterial>(`/api/building-materials/${id}/`),
  })
  const back = () => nav({ to: "/building-materials/$id", params: { id } })

  return (
    <EditPageShell
      crumbs={[
        { label: "Building materials", to: "/building-materials" },
        q.data ? { label: q.data.name } : { label: "…" },
        { label: "Edit" },
      ]}
      title={q.data ? `Edit ${q.data.name}` : "Edit building material"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <BuildingMaterialForm
          material={q.data}
          onSaved={back}
          onCancel={back}
        />
      )}
    </EditPageShell>
  )
}
