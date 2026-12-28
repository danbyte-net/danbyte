import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { Paginated } from "@/lib/api"
import { FormText } from "@/components/forms"

import type { SetupController } from "./use-setup"

/** First site (tenant): a site and, optionally, a location in it. Blank
 * skips; the site is created on Continue (useSetup.saveSite). */
export function SiteStep({ c }: { c: SetupController }) {
  const { draft, update, errors } = c
  const sites = useQuery({
    queryKey: ["sites", "setup-count"],
    queryFn: () =>
      api<Paginated<{ id: string; name: string }>>("/api/sites/?page_size=1"),
  })
  const others = (sites.data?.count ?? 0) - (draft.createdSite ? 1 : 0)
  return (
    <div className="grid gap-4">
      {others > 0 && !draft.createdSite && (
        <p className="text-xs text-muted-foreground">
          This tenant has {others} site{others === 1 ? "" : "s"}. Add another,
          or skip.
        </p>
      )}
      <div className="grid gap-3 sm:grid-cols-[1fr_11rem]">
        <FormText
          label="Site name"
          required={!draft.createdSite}
          value={draft.siteName}
          onChange={(siteName) => update({ siteName })}
          placeholder="HQ, DC-1, Home lab…"
          error={errors.name}
          autoFocus
        />
        <FormText
          label="Short name"
          info="Used in place of the name where names are generated, such as blueprint device names and labels. Optional."
          value={draft.siteCode}
          onChange={(siteCode) => update({ siteCode })}
          placeholder="KBH"
          error={errors.code}
          disabled={!draft.siteName.trim() && !draft.createdSite}
        />
      </div>
      <FormText
        label="Location"
        info="A room, floor or area inside the site. Optional."
        value={draft.locationName}
        onChange={(locationName) => update({ locationName })}
        placeholder="Server room, Floor 2…"
        error={errors.location_name}
        disabled={!draft.siteName.trim() && !draft.createdSite}
      />
    </div>
  )
}
