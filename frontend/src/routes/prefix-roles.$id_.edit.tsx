import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { PrefixRole } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { PrefixRoleForm } from "@/components/prefix-role-form"

export const Route = createFileRoute("/prefix-roles/$id_/edit")({
  component: EditPrefixRolePage,
})

function EditPrefixRolePage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["prefix-role", id],
    queryFn: () => api<PrefixRole>(`/api/prefix-roles/${id}/`),
  })
  const back = () => nav({ to: "/prefix-roles/$id", params: { id } })

  return (
    <EditPageShell
      crumbs={[
        { label: "Prefix roles", to: "/prefix-roles" },
        q.data
          ? { label: q.data.name, to: "/prefix-roles/$id", params: { id } }
          : { label: "…" },
        { label: "Edit" },
      ]}
      title={q.data ? `Edit ${q.data.name}` : "Edit prefix role"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <PrefixRoleForm role={q.data} onSaved={back} onCancel={back} />
      )}
    </EditPageShell>
  )
}
