import { createFileRoute } from "@tanstack/react-router"

import { DateTimeCard } from "@/components/settings/date-time-card"
import { FileTypesCard } from "@/components/settings/file-types-card"
import {
  DefaultLookCard,
  IdentityCard,
} from "@/components/settings/general-cards"
import { ObjectNumbersCard } from "@/components/settings/object-numbers-card"
import { ReportCoverCard } from "@/components/settings/report-cover-card"
import { SettingsGrid } from "@/components/settings/settings-card"
import { SettingsPage, Shown } from "@/components/settings/settings-page"

export const Route = createFileRoute("/settings/general")({
  component: () => (
    <SettingsPage page="general">
      <SettingsGrid>
        <Shown card="general.identity">
          <IdentityCard />
        </Shown>
        <Shown card="general.look">
          <DefaultLookCard />
        </Shown>
        <DateTimeCard />
        <ObjectNumbersCard />
        <Shown card="general.report-cover">
          <ReportCoverCard />
        </Shown>
        <FileTypesCard />
      </SettingsGrid>
    </SettingsPage>
  ),
})
