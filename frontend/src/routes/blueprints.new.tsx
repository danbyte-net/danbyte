import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { BlueprintForm } from "@/components/blueprints/blueprint-form"
import { EditPageShell } from "@/components/edit-page-shell"

export const Route = createFileRoute("/blueprints/new")({
  component: NewBlueprintPage,
})

function NewBlueprintPage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      crumbs={[{ label: "Blueprints", to: "/blueprints" }, { label: "Add" }]}
      title="Add blueprint"
    >
      <BlueprintForm
        onSaved={(b) => nav({ to: "/blueprints/$id", params: { id: b.id } })}
        onCancel={() => nav({ to: "/blueprints" })}
      />
    </EditPageShell>
  )
}
