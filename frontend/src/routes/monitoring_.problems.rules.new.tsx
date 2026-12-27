import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { useUrlText } from "@/lib/use-url-state"
import { EditPageShell } from "@/components/edit-page-shell"
import { ProblemRuleForm } from "@/components/problems/rule-form"

export const Route = createFileRoute("/monitoring_/problems/rules/new")({
  component: NewProblemRulePage,
})

function NewProblemRulePage() {
  const nav = useNavigate()
  const [team] = useUrlText("team")
  // Back to where the button was.
  const back = () =>
    team
      ? nav({
          to: "/monitoring/on-call/$id",
          params: { id: team },
          search: { tab: "rules" } as never,
        })
      : nav({ to: "/monitoring/problems", search: { tab: "rules" } as never })
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "Problems", to: "/monitoring/problems" },
        { label: "New rule" },
      ]}
      title="New rule"
    >
      <ProblemRuleForm
        team={team || undefined}
        onSaved={back}
        onCancel={back}
      />
    </EditPageShell>
  )
}
