import { ListChecks, Rocket, Sparkles } from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { SettingsCard } from "@/components/settings/settings-card"
import { openWhatsNew } from "@/lib/whats-new"

import { openGettingStarted } from "./checklist"
import { openSetupWizard } from "./setup-wizard"

export interface Guide {
  id: string
  label: string
  icon: LucideIcon
  open: () => void
}

/** The guides Settings → Preferences can show again, one button each, in
 * order. Another guide is one more entry here. */
export const GUIDES: Guide[] = [
  {
    id: "setup",
    label: "Run setup again",
    icon: Rocket,
    open: openSetupWizard,
  },
  {
    id: "checklist",
    label: "Show getting started",
    icon: ListChecks,
    open: openGettingStarted,
  },
  {
    id: "whats-new",
    label: "Show what's new",
    icon: Sparkles,
    open: openWhatsNew,
  },
]

/** Preferences → Guides: reopen the first-run guides on demand. */
export function GuidesCard({ guides = GUIDES }: { guides?: Guide[] }) {
  return (
    <SettingsCard
      title="Guides"
      description="Show the first-run guides again."
      layout="plain"
      footer={
        <div className="flex flex-wrap gap-2">
          {guides.map((g) => (
            <Button key={g.id} type="button" variant="outline" onClick={g.open}>
              <g.icon className="h-3.5 w-3.5" /> {g.label}
            </Button>
          ))}
        </div>
      }
    >
      <></>
    </SettingsCard>
  )
}
