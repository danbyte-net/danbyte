import { createFileRoute } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { ReadyMadeRules } from "@/components/tag-rules/ready-made"

export const Route = createFileRoute("/tag-rules/ready-made")({
  component: ReadyMadePage,
})

function ReadyMadePage() {
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Tags", to: "/tags" }, { label: "Ready-made rules" }]}
      title="Ready-made rules"
      subtitle="Turn on what you want. Each one becomes a rule of your own that you can change."
    >
      <ReadyMadeRules />
    </EditPageShell>
  )
}
