import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { TagRule } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { DraftGone } from "@/components/assist/draft-gone"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { TagRuleForm } from "@/components/tag-rules/tag-rule-form"
import { draftSearch, useRuleDraft } from "@/lib/use-rule-draft"

export const Route = createFileRoute("/tag-rules/$id_/edit")({
  validateSearch: draftSearch,
  component: EditTagRulePage,
})

function EditTagRulePage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const { draft } = Route.useSearch()
  const made = useRuleDraft("tagrule", draft, id)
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
      {made.gone && <DraftGone />}
      {q.isError ? (
        <QueryError error={q.error} />
      ) : q.data && !made.loading ? (
        <TagRuleForm
          key={draft ?? ""}
          draft={made.draft}
          rule={q.data}
          onSaved={back}
          onCancel={back}
        />
      ) : (
        <Loading />
      )}
    </EditPageShell>
  )
}
