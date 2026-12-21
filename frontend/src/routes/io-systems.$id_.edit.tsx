import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { IoSystem } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { IoSystemForm } from "@/components/io-system-form"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/io-systems/$id_/edit")({
  component: EditPage,
})

function EditPage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["io-system", id],
    queryFn: () => api<IoSystem>(`/api/io-systems/${id}/`),
  })
  const back = () => nav({ to: "/io-systems/$id", params: { id } })
  return (
    <EditPageShell
      crumbs={[
        { label: "Stations", to: "/stations" },
        { label: q.data?.name ?? "…" },
        { label: "Edit" },
      ]}
      title="Edit I/O system"
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <IoSystemForm
          item={q.data}
          siteId={q.data.site?.id}
          onSaved={back}
          onCancel={back}
        />
      )}
    </EditPageShell>
  )
}
