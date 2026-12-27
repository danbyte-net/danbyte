import { createFileRoute, useNavigate } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { ProblemRule } from "@/lib/problems"
import { EditPageShell } from "@/components/edit-page-shell"
import { Loading } from "@/components/loading"
import { ProblemRuleForm } from "@/components/problems/rule-form"
import { problemKey } from "@/components/problems/use-problems"
import { QueryError } from "@/components/query-error"

export const Route = createFileRoute("/monitoring_/problems/rules/$id_/edit")({
  component: EditProblemRulePage,
})

function EditProblemRulePage() {
  const { id } = Route.useParams()
  const nav = useNavigate()
  const q = useQuery({
    queryKey: problemKey("rule", id),
    queryFn: () => api<ProblemRule>(`/api/problems/rules/${id}/`),
  })
  const back = () =>
    nav({ to: "/monitoring/problems", search: { tab: "rules" } as never })
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Problems", to: "/monitoring/problems" },
        { label: q.data?.name ?? "…" },
        { label: "Edit" },
      ]}
      title={q.data?.name ?? "Edit rule"}
    >
      {q.isLoading && <Loading />}
      {q.isError && <QueryError error={q.error} />}
      {q.data && (
        <ProblemRuleForm rule={q.data} onSaved={back} onCancel={back} />
      )}
    </EditPageShell>
  )
}
