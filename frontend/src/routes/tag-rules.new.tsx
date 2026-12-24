import { createFileRoute, useNavigate } from "@tanstack/react-router"

import { EditPageShell } from "@/components/edit-page-shell"
import { DraftGone } from "@/components/assist/draft-gone"
import { Loading } from "@/components/loading"
import { TagRuleForm } from "@/components/tag-rules/tag-rule-form"
import { draftSearch, useRuleDraft } from "@/lib/use-rule-draft"

export const Route = createFileRoute("/tag-rules/new")({
  validateSearch: draftSearch,
  component: NewTagRulePage,
})

function NewTagRulePage() {
  const nav = useNavigate()
  const { draft } = Route.useSearch()
  const made = useRuleDraft("tagrule", draft)
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Tags", to: "/tags" }, { label: "New automatic tag" }]}
      title="New automatic tag"
      subtitle="Danbyte adds the tag to the hosts that match, and takes it off when they no longer do."
    >
      {made.gone && <DraftGone />}
      {made.loading ? (
        <Loading />
      ) : (
        <TagRuleForm
          key={draft ?? ""}
          draft={made.draft}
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
      )}
    </EditPageShell>
  )
}
