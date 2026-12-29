import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { CableTypeForm } from "@/components/cable-type-form"
import { EditPageShell } from "@/components/edit-page-shell"

export const Route = createFileRoute("/cable-types/new")({
  component: NewCableTypePage,
})

function NewCableTypePage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Cable types", to: "/cable-types" }, { label: "Add" }]}
      title="Add cable type"
    >
      <CableTypeForm
        onSaved={(t) => nav({ to: "/cable-types/$id", params: { id: t.id } })}
        onCancel={() => nav({ to: "/cable-types" })}
      />
    </EditPageShell>
  )
}
