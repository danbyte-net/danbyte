import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { TagRule } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { TagRuleForm } from "@/components/tag-rules/tag-rule-form"

export const Route = createFileRoute("/tag-rules/$id_/edit")({
  component: EditTagRulePage,
})

function EditTagRulePage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const back = () => nav({ to: "/tag-rules/$id", params: { id } })
  const q = useQuery({
    queryKey: ["tag-rule", id],
    queryFn: () => api<TagRule>(`/api/tag-rules/${id}/`),
  })
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Tags", to: "/tags" }, { label: "Edit automatic tag" }]}
      title="Edit automatic tag"
    >
      {q.isError ? (
        <QueryError error={q.error} />
      ) : q.data ? (
        <TagRuleForm rule={q.data} onSaved={back} onCancel={back} />
      ) : (
        <Loading />
      )}
    </EditPageShell>
  )
}
