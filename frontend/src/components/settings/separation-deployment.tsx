import { useEffect, useState } from "react"

import type { PeopleVisibility } from "@/lib/api"
import { FormCheckbox } from "@/components/forms"
import {
  PeoplePagesField,
  PeopleVisibilityField,
} from "@/components/settings/people-visibility"
import { SettingsCard, SettingsGrid } from "@/components/settings/settings-card"
import { useMe } from "@/lib/use-me"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

/** The deployment half of separation: the default every tenant inherits
 * until it overrides. Rendered by the Separation page under its Deployment
 * scope (#51). */
export function SeparationDeploymentCards() {
  return (
    <SettingsGrid>
      <SeparationCard />
      <DelegationCard />
      <LastSeenCard />
    </SettingsGrid>
  )
}

function SeparationCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [separation, setSeparation] = useState(false)
  const [siteSettings, setSiteSettings] = useState(false)
  const [names, setNames] = useState<PeopleVisibility>("tenant")
  const [pages, setPages] = useState(true)

  useEffect(() => {
    if (data) {
      setSeparation(data.enhanced_site_separation)
      setSiteSettings(data.allow_site_settings)
      setNames(data.people_visibility)
      setPages(data.people_pages)
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Site separation"
      description="Used by every tenant without its own settings."
      onSave={() =>
        save.mutate({
          key: "separation",
          patch: {
            enhanced_site_separation: separation,
            allow_site_settings: siteSettings,
            people_visibility: names,
            people_pages: pages,
          },
        })
      }
      dirty={
        separation !== data.enhanced_site_separation ||
        siteSettings !== data.allow_site_settings ||
        names !== data.people_visibility ||
        pages !== data.people_pages
      }
      saving={savingKey === "separation"}
    >
      <FormCheckbox
        label="Offer users only their own sites in forms"
        checked={separation}
        onChange={setSeparation}
        hint="For users who can change only some sites. New objects get their site. What they can see does not change."
      />
      <FormCheckbox
        label="Site administrators can change settings of their site"
        checked={siteSettings}
        onChange={setSiteSettings}
        hint="Site administrators are users who can edit the site or have the site settings permission. They can set the mail server of the site."
      />
      <PeopleVisibilityField value={names} onChange={setNames} />
      <PeoplePagesField value={pages} onChange={setPages} />
    </SettingsCard>
  )
}

function DelegationCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [delegate, setDelegate] = useState(false)

  useEffect(() => {
    if (data) setDelegate(data.allow_site_editor_delegation)
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Site access"
      onSave={() =>
        save.mutate({
          key: "sharing",
          patch: { allow_site_editor_delegation: delegate },
        })
      }
      dirty={delegate !== data.allow_site_editor_delegation}
      saving={savingKey === "sharing"}
    >
      <FormCheckbox
        label="Site administrators can give others read access to their site"
        checked={delegate}
        onChange={setDelegate}
        hint="Only read access, and only to sites they can edit themselves."
      />
    </SettingsCard>
  )
}

/** Superusers only: the server refuses it from anybody else. */
function LastSeenCard() {
  const { me } = useMe()
  const { data, save, savingKey } = useDeploymentSettings()
  const [shown, setShown] = useState(true)

  useEffect(() => {
    if (data) setShown(data.show_last_seen)
  }, [data])

  if (!data || !me.is_superuser) return null
  return (
    <SettingsCard
      title="Last seen"
      description="Only the last time, for all tenants."
      onSave={() =>
        save.mutate({ key: "last-seen", patch: { show_last_seen: shown } })
      }
      dirty={shown !== data.show_last_seen}
      saving={savingKey === "last-seen"}
    >
      <FormCheckbox
        label="Show when users were last active"
        checked={shown}
        onChange={setShown}
        info="Off deletes the saved times. Only a superuser can change this."
      />
    </SettingsCard>
  )
}
