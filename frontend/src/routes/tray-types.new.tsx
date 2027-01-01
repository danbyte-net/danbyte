import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { TrayTypeForm } from "@/components/tray-type-form"

export const Route = createFileRoute("/tray-types/new")({
  component: NewTrayTypePage,
})

function NewTrayTypePage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Tray types", to: "/tray-types" }, { label: "Add" }]}
      title="Add tray type"
    >
      <TrayTypeForm
        onSaved={(t) => nav({ to: "/tray-types/$id", params: { id: t.id } })}
        onCancel={() => nav({ to: "/tray-types" })}
      />
    </EditPageShell>
  )
}
