import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { OnCallTeamForm } from "@/components/oncall/team-form"

export const Route = createFileRoute("/on-call/new")({
  component: NewOnCallTeamPage,
})

function NewOnCallTeamPage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "On-call", to: "/on-call" }, { label: "New team" }]}
      title="New on-call team"
    >
      <OnCallTeamForm
        onSaved={() =>
          nav({ to: "/on-call", search: { tab: "schedule" } as never })
        }
        onCancel={() =>
          nav({ to: "/on-call", search: { tab: "schedule" } as never })
        }
      />
    </EditPageShell>
  )
}
