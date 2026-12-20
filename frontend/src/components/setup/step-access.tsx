import { Building2, UsersRound } from "lucide-react"

import { useSiteAccessDirectory } from "@/components/site-access/site-access"
import {
  DirectorySourceSelect,
  SiteAccessOptions,
  SiteAccessPreviewList,
} from "@/components/site-access/site-access-fields"

import { ChoiceCards } from "./choice-card"
import type { SetupController } from "./use-setup"

/** Site access: one IT team makes nothing; local IT makes a group per site,
 * listed here before Continue does it. */
export function AccessStep({ c }: { c: SetupController }) {
  const { draft, update, access } = c
  const local = draft.siteAccess === "local"
  const sources = useSiteAccessDirectory(undefined, local).data?.sources ?? []
  return (
    <div className="grid gap-5">
      <ChoiceCards
        label="Who manages your sites?"
        choices={[
          {
            value: "one",
            label: "One IT team",
            line: "Everyone works on every site.",
            icon: UsersRound,
          },
          {
            value: "local",
            label: "Local IT at each site",
            line: "Each site's IT edits only its own site.",
            icon: Building2,
          },
        ]}
        value={draft.siteAccess}
        onChange={(siteAccess) => update({ siteAccess })}
      />
      {local && (
        <SiteAccessOptions
          see={draft.see}
          onSee={(see) => update({ see })}
          headOffice={draft.headOffice}
          onHeadOffice={(headOffice) => update({ headOffice })}
        />
      )}
      {local && (
        <DirectorySourceSelect
          sources={sources}
          value={draft.directory.source}
          onChange={(source) =>
            update({ directory: { ...draft.directory, source } })
          }
        />
      )}
      {(local || access.data) && (
        <SiteAccessPreviewList
          preview={access}
          directory={local ? draft.directory : undefined}
          sources={sources}
          onDirectory={(directory) => update({ directory })}
        />
      )}
    </div>
  )
}
