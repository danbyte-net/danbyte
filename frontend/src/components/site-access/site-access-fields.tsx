import type { SiteAccessResult, SiteAccessSee } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Field, FormCheckbox } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"

import type { SiteAccessPreview } from "./site-access"

const SEE = [
  { value: "all", label: "All sites" },
  { value: "own", label: "Only their own" },
] as const

/** What local IT sees, and the Head office group. */
export function SiteAccessOptions({
  see,
  onSee,
  headOffice,
  onHeadOffice,
}: {
  see: SiteAccessSee
  onSee: (v: SiteAccessSee) => void
  headOffice: boolean
  onHeadOffice: (v: boolean) => void
}) {
  return (
    <div className="grid gap-4">
      <Field label="Local IT can see" group>
        <SegmentedTabs<SiteAccessSee>
          label="Local IT can see"
          value={see}
          onValueChange={onSee}
          items={SEE}
        />
      </Field>
      <FormCheckbox
        label="Head office group"
        info="Views everything, changes nothing, and starts on the Sites dashboard."
        checked={headOffice}
        onChange={onHeadOffice}
      />
    </div>
  )
}

function reach(g: SiteAccessResult["groups"][number]) {
  if (g.kind === "head_office")
    return g.sees === "all" ? "Views all sites" : "Views some sites"
  const sees = g.sees === "all" ? "views all sites" : "views only its own"
  return g.edits ? `Edits ${g.site?.name}, ${sees}` : `Edits nothing, ${sees}`
}

/** Exactly what will be made, reused and changed. */
export function SiteAccessPreviewList({
  preview,
}: {
  preview: SiteAccessPreview
}) {
  if (preview.error) return <QueryError error={preview.error} />
  if (!preview.data) return <Loading />
  const { groups, changes } = preview.data
  if (!groups.length && !changes.length)
    return <p className="text-xs text-muted-foreground">Nothing to change.</p>
  return (
    <ul
      aria-label="What will happen"
      className="max-h-56 divide-y divide-border overflow-y-auto rounded-md border border-border"
    >
      {groups.map((g) => (
        <li
          key={g.site?.id ?? g.kind}
          className="flex items-center gap-3 px-3 py-1.5"
        >
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm">{g.name}</span>
            <span className="block truncate text-xs text-muted-foreground">
              {[reach(g), ...g.notes].join(" · ")}
            </span>
          </span>
          <Badge variant={g.action === "create" ? "success" : "secondary"}>
            {g.action === "create" ? "New" : "Kept as is"}
          </Badge>
        </li>
      ))}
      {changes.map((c) => (
        <li key={c} className="px-3 py-1.5 text-xs text-muted-foreground">
          {c}
        </li>
      ))}
    </ul>
  )
}
