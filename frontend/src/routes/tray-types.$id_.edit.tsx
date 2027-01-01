import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { TrayType } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { TrayTypeForm } from "@/components/tray-type-form"

export const Route = createFileRoute("/tray-types/$id_/edit")({
  component: EditTrayTypePage,
})

function EditTrayTypePage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: ["tray-type", id],
    queryFn: () => api<TrayType>(`/api/tray-types/${id}/`),
  })
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Tray types", to: "/tray-types" },
        q.data
          ? { label: q.data.name, to: "/tray-types/$id", params: { id } }
          : { label: "…" },
        { label: "Edit" },
      ]}
      title={q.data ? `Edit ${q.data.name}` : "Edit tray type"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <TrayTypeForm
          trayType={q.data}
          // Its trays keep what they have; the page asks about them.
          onSaved={(t) =>
            nav({
              to: "/tray-types/$id",
              params: { id },
              search: t.tray_count > 0 ? { saved: true } : {},
            })
          }
          onCancel={() => nav({ to: "/tray-types/$id", params: { id } })}
        />
      )}
    </EditPageShell>
  )
}
