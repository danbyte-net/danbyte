import { useEffect, useState } from "react"

import type { PeopleVisibility } from "@/lib/api"
import { FormCheckbox } from "@/components/forms"
import { PeopleVisibilityField } from "@/components/settings/people-visibility"
import { SettingsCard, SettingsGrid } from "@/components/settings/settings-card"
import { useDeploymentSettings } from "@/components/settings/use-deployment-settings"

/** The deployment half of separation: the default every tenant inherits
 * until it overrides. Rendered by the Separation page under its Deployment
 * scope (#51). */
export function SeparationDeploymentCards() {
  return (
    <SettingsGrid>
      <SeparationCard />
      <DelegationCard />
    </SettingsGrid>
  )
}

function SeparationCard() {
  const { data, save, savingKey } = useDeploymentSettings()
  const [separation, setSeparation] = useState(false)
  const [siteSettings, setSiteSettings] = useState(false)
  const [names, setNames] = useState<PeopleVisibility>("tenant")

  useEffect(() => {
    if (data) {
      setSeparation(data.enhanced_site_separation)
      setSiteSettings(data.allow_site_settings)
      setNames(data.people_visibility)
    }
  }, [data])

  if (!data) return null
  return (
    <SettingsCard
      title="Site separation"
      description="The default every tenant inherits until it overrides."
      onSave={() =>
        save.mutate({
          key: "separation",
          patch: {
            enhanced_site_separation: separation,
            allow_site_settings: siteSettings,
            people_visibility: names,
          },
        })
      }
      dirty={
        separation !== data.enhanced_site_separation ||
        siteSettings !== data.allow_site_settings ||
        names !== data.people_visibility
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
