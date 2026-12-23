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
      own="separation"
      description="The default every tenant inherits until it overrides."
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
      saveLabel="Save separation"
    >
      <FormCheckbox
        label="Enhanced site separation"
        checked={separation}
        onChange={setSeparation}
        hint="Each site behaves like a mini-tenant for site-scoped users: pickers offer only their sites, new objects default there, shared (site-less) objects stay read-only. Admins and cross-site users are unaffected."
      />
      <FormCheckbox
        label="Let site admins manage their site's settings"
        checked={siteSettings}
        onChange={setSiteSettings}
        hint="Site editors (and holders of a sitesettings grant) get a Settings → This site section - e.g. their own email delivery."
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
      title="Delegation"
      own="sharing"
      description="Opt-in features, off by default."
      onSave={() =>
        save.mutate({
          key: "sharing",
          patch: { allow_site_editor_delegation: delegate },
        })
      }
      dirty={delegate !== data.allow_site_editor_delegation}
      saving={savingKey === "sharing"}
      saveLabel="Save delegation"
    >
      <FormCheckbox
        label="Let site editors invite their own viewers"
        checked={delegate}
        onChange={setDelegate}
        hint="A local site editor may grant read-only access to the site(s) they edit - never editors, never other sites."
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
      description="One time per person, no history. For the whole install."
      onSave={() =>
        save.mutate({ key: "last-seen", patch: { show_last_seen: shown } })
      }
      dirty={shown !== data.show_last_seen}
      saving={savingKey === "last-seen"}
      saveLabel="Save last seen"
    >
      <FormCheckbox
        label="Show when people were last seen"
        checked={shown}
        onChange={setShown}
        info="Turning it off deletes the times that are stored, and no new ones are written."
      />
    </SettingsCard>
  )
}
