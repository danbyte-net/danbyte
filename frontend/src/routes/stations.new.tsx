import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { StationForm } from "@/components/station-form"

export const Route = createFileRoute("/stations/new")({
  validateSearch: (s: Record<string, unknown>): { controller?: string } =>
    typeof s.controller === "string" ? { controller: s.controller } : {},
  component: NewPage,
})

function NewPage() {
  const nav = useNavigate()
  const { controller } = Route.useSearch()
  return (
    <EditPageShell
      crumbs={[{ label: "Stations", to: "/stations" }, { label: "Add" }]}
      title="Add station"
    >
      <StationForm
        controllerId={controller}
        onSaved={(s) => nav({ to: "/stations/$id", params: { id: s.id } })}
        onCancel={() => nav({ to: "/stations" })}
      />
    </EditPageShell>
  )
}
