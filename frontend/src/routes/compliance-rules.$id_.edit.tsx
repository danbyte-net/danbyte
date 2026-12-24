import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api, type ComplianceRule } from "@/lib/api"
import { EditPageShell } from "@/components/edit-page-shell"
import { DraftGone } from "@/components/assist/draft-gone"
import { Loading } from "@/components/loading"
import { ComplianceRuleForm } from "@/components/compliance/rule-form"
import { QueryError } from "@/components/query-error"
import { draftSearch, useRuleDraft } from "@/lib/use-rule-draft"

export const Route = createFileRoute("/compliance-rules/$id_/edit")({
  validateSearch: draftSearch,
  component: EditRulePage,
})

function EditRulePage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const { draft } = Route.useSearch()
  const made = useRuleDraft("compliancerule", draft, id)
  const back = () => nav({ to: "/compliance", search: { tab: "rules" } })

  const q = useQuery({
    queryKey: ["compliance-rule", id],
    queryFn: () => api<ComplianceRule>(`/api/compliance-rules/${id}/`),
  })

  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Compliance", to: "/compliance" },
        { label: "Edit rule" },
      ]}
      title="Edit compliance rule"
    >
      {made.gone && <DraftGone />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && !made.loading ? (
        <ComplianceRuleForm
          key={draft ?? ""}
          draft={made.draft}
          rule={q.data}
          onSaved={back}
          onCancel={back}
        />
      ) : (
        !q.isError && <Loading />
      )}
    </EditPageShell>
  )
}
