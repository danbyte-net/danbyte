import type { PeopleVisibility } from "@/lib/api"
import { FormCheckbox } from "@/components/forms"
import { LevelCard, useMirrored } from "@/components/settings/levels"
import {
  PeoplePagesField,
  PeopleVisibilityField,
} from "@/components/settings/people-visibility"

interface Separation extends Record<string, unknown> {
  enhanced_site_separation: boolean
  allow_site_settings: boolean
  people_visibility: PeopleVisibility
  people_pages: boolean
}

/** Its own card: it is a security boundary, not to be changed in passing. */
export function SiteSeparationCard() {
  const stores = useMirrored<Separation>("override_separation", [
    "enhanced_site_separation",
    "allow_site_settings",
    "people_visibility",
    "people_pages",
  ])
  return (
    <LevelCard<Separation>
      title="Site separation"
      group="separation"
      stores={stores}
    >
      {(f) => (
        <>
          <FormCheckbox
            label="Enhanced site separation"
            checked={f.value.enhanced_site_separation}
            onChange={(v) => f.set("enhanced_site_separation", v)}
            hint="For users with permissions at some sites only. They pick from their own sites, new objects go there, and objects without a site are read-only for them."
          />
          <FormCheckbox
            label="Site administrators can change their site's settings"
            checked={f.value.allow_site_settings}
            onChange={(v) => f.set("allow_site_settings", v)}
            hint="They get Settings → Email with a mail server for their site."
          />
          <PeopleVisibilityField
            value={f.value.people_visibility}
            onChange={(v) => f.set("people_visibility", v)}
          />
          <PeoplePagesField
            value={f.value.people_pages}
            onChange={(v) => f.set("people_pages", v)}
          />
        </>
      )}
    </LevelCard>
  )
}

interface Delegation extends Record<string, unknown> {
  allow_site_editor_delegation: boolean
}

export function DelegationCard() {
  const stores = useMirrored<Delegation>("override_sharing", [
    "allow_site_editor_delegation",
  ])
  return (
    <LevelCard<Delegation> title="Delegation" group="sharing" stores={stores}>
      {(f) => (
        <FormCheckbox
          label="Site administrators can invite viewers"
          checked={f.value.allow_site_editor_delegation}
          onChange={(v) => f.set("allow_site_editor_delegation", v)}
          hint="They can give read-only access to their own sites."
        />
      )}
    </LevelCard>
  )
}
