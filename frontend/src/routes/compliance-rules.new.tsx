import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { DraftGone } from "@/components/assist/draft-gone"
import { Loading } from "@/components/loading"
import { ComplianceRuleForm } from "@/components/compliance/rule-form"
import { draftSearch, useRuleDraft } from "@/lib/use-rule-draft"

export const Route = createFileRoute("/compliance-rules/new")({
  validateSearch: draftSearch,
  component: NewRulePage,
})

function NewRulePage() {
  const nav = useNavigate()
  const { draft } = Route.useSearch()
  const made = useRuleDraft("compliancerule", draft)
  const back = () => nav({ to: "/compliance", search: { tab: "rules" } })
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Compliance", to: "/compliance" },
        { label: "New rule" },
      ]}
      title="New compliance rule"
      subtitle="Assert a property over your data."
    >
      {made.gone && <DraftGone />}
      {made.loading ? (
        <Loading />
      ) : (
        <ComplianceRuleForm
          key={draft ?? ""}
          draft={made.draft}
          onSaved={back}
          onCancel={back}
        />
      )}
    </EditPageShell>
  )
}
