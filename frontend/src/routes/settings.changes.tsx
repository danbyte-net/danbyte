import { createFileRoute } from "@tanstack/react-router"

import { ApprovalRulesCard } from "@/components/change-sets/approval-rules"
import { SettingsPage, Shown } from "@/components/settings/settings-page"
import { WriteModeCard } from "@/components/settings/write-mode-card"

export const Route = createFileRoute("/settings/changes")({
  component: () => (
    <SettingsPage page="changes">
      <div className="max-w-5xl space-y-4">
        <Shown card="changes.approval-rules">
          <ApprovalRulesCard />
        </Shown>
        <WriteModeCard />
      </div>
    </SettingsPage>
  ),
})
