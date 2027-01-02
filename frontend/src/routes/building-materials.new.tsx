import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { BuildingMaterialForm } from "@/components/building-material-form"

export const Route = createFileRoute("/building-materials/new")({
  component: NewBuildingMaterialPage,
})

function NewBuildingMaterialPage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      crumbs={[
        { label: "Building materials", to: "/building-materials" },
        { label: "Add" },
      ]}
      title="Add building material"
    >
      <BuildingMaterialForm
        onSaved={(t) =>
          nav({ to: "/building-materials/$id", params: { id: t.id } })
        }
        onCancel={() => nav({ to: "/building-materials" })}
      />
    </EditPageShell>
  )
}
