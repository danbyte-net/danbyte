import { useState } from "react"
import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { BlueprintForm } from "@/components/blueprints/blueprint-form"
import { clearDraft, readDraft } from "@/components/blueprints/draft"
import { EditPageShell } from "@/components/edit-page-shell"

export const Route = createFileRoute("/blueprints/new")({
  // ?draft=1: open the body Save as blueprint or an import left to review.
  validateSearch: (s: Record<string, unknown>): { draft?: 1 } =>
    s.draft === 1 || s.draft === "1" ? { draft: 1 } : {},
  component: NewBlueprintPage,
})

function NewBlueprintPage() {
  const nav = useNavigate()
  const { draft: fromDraft } = Route.useSearch()
  const [draft] = useState(() => (fromDraft ? readDraft() : null))
  return (
    <EditPageShell
      crumbs={[{ label: "Blueprints", to: "/blueprints" }, { label: "Add" }]}
      title={draft ? "Review blueprint" : "Add blueprint"}
    >
      <BlueprintForm
        draft={draft}
        onSaved={(b) => {
          clearDraft()
          void nav({ to: "/blueprints/$id", params: { id: b.id } })
        }}
        onCancel={() => {
          clearDraft()
          void nav({ to: "/blueprints" })
        }}
      />
    </EditPageShell>
  )
}
