import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { OnCallTeamForm } from "@/components/oncall/team-form"

export const Route = createFileRoute("/monitoring_/on-call/new")({
  component: NewOnCallTeamPage,
})

function NewOnCallTeamPage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      wide
      crumbs={[
        { label: "On-call", to: "/monitoring/on-call" },
        { label: "New team" },
      ]}
      title="New on-call team"
    >
      <OnCallTeamForm
        onSaved={() => nav({ to: "/monitoring/on-call" })}
        onCancel={() => nav({ to: "/monitoring/on-call" })}
      />
    </EditPageShell>
  )
}
