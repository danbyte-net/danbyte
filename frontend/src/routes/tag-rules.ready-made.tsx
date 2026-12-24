import { useState } from "react"
import { createFileRoute } from "@tanstack/react-router"

import { useMe } from "@/lib/use-me"
import { RulePackDialog } from "@/components/compliance/rule-pack"
import { EditPageShell } from "@/components/edit-page-shell"
import { ReadyMadeRules } from "@/components/tag-rules/ready-made"
import { Button } from "@/components/ui/button"

export const Route = createFileRoute("/tag-rules/ready-made")({
  component: ReadyMadePage,
})

function ReadyMadePage() {
  const { canDo } = useMe()
  const [pack, setPack] = useState(false)
  return (
    <EditPageShell
      wide
      crumbs={[{ label: "Rules", to: "/rules" }, { label: "Ready-made rules" }]}
      title="Ready-made rules"
      subtitle="Turn on what you want. Each one becomes a rule of your own that you can change."
    >
      {canDo("compliancerule", "add") && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-4 py-3">
          <p className="text-[13px]">
            The rule pack has checks on what is missing or wrong in your data.
          </p>
          <Button size="sm" variant="outline" onClick={() => setPack(true)}>
            Rule pack
          </Button>
          <RulePackDialog open={pack} onOpenChange={setPack} />
        </div>
      )}
      <ReadyMadeRules />
    </EditPageShell>
  )
}
