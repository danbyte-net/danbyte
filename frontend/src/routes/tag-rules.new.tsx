import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { TagRuleForm } from "@/components/tag-rules/tag-rule-form"

export const Route = createFileRoute("/tag-rules/new")({
  component: NewTagRulePage,
})

function NewTagRulePage() {
  const nav = useNavigate()
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Tags", to: "/tags" }, { label: "New automatic tag" }]}
      title="New automatic tag"
      subtitle="Danbyte adds the tag to the hosts that match, and takes it off when they no longer do."
    >
      <TagRuleForm
        onSaved={(r) =>
          nav({
            to: "/tag-rules/$id",
            params: { id: r.id },
            search: { tab: "hosts" } as never,
          })
        }
        onCancel={() =>
          nav({ to: "/tags", search: { tab: "automatic" } as never })
        }
      />
    </EditPageShell>
  )
}
