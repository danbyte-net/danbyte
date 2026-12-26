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
            label="Offer users only their own sites in forms"
            checked={f.value.enhanced_site_separation}
            onChange={(v) => f.set("enhanced_site_separation", v)}
            hint="For users who can change only some sites. New objects get their site. What they can see does not change."
          />
          <FormCheckbox
            label="Site administrators can change settings of their site"
            checked={f.value.allow_site_settings}
            onChange={(v) => f.set("allow_site_settings", v)}
            hint="Site administrators are users who can edit the site or have the site settings permission. They can set the mail server of the site."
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
    <LevelCard<Delegation> title="Site access" group="sharing" stores={stores}>
      {(f) => (
        <FormCheckbox
          label="Site administrators can give others read access to their site"
          checked={f.value.allow_site_editor_delegation}
          onChange={(v) => f.set("allow_site_editor_delegation", v)}
          hint="Only read access, and only to sites they can edit themselves."
        />
      )}
    </LevelCard>
  )
}
