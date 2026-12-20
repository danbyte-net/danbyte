import type {
  SiteAccessResult,
  SiteAccessSee,
  SiteAccessSource,
} from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Field, FormCheckbox, FormCombobox } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"

import { rowKey } from "./site-access"
import type { DirectoryDraft, SiteAccessPreview } from "./site-access"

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
        info="Edits every site, and starts on the Sites dashboard."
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

/** The setup's directory column: where its groups come from. Shown only
 * when a directory or SSO provider is set up that the caller may manage. */
export function DirectorySourceSelect({
  sources,
  value,
  onChange,
}: {
  sources: SiteAccessSource[]
  value: string | null
  onChange: (v: string | null) => void
}) {
  if (!sources.length) return null
  return (
    <FormCombobox
      label="Directory groups from"
      info="At each sign-in, members of the group typed per row get its rights."
      value={value}
      onChange={onChange}
      noneLabel="None"
      options={sources.map((s) => ({ value: s.id, label: s.name }))}
    />
  )
}

/** Count of directory groups the request would map. */
export function directoryChanges(result: SiteAccessResult | undefined) {
  return (
    result?.groups.filter((g) => g.directory?.action === "create").length ?? 0
  )
}

export function directoryTaken(result: SiteAccessResult | undefined) {
  return !!result?.groups.some((g) => g.directory?.action === "taken")
}

/** Exactly what will be made, reused and changed; with `directory`, a
 * directory or SSO group per row. */
export function SiteAccessPreviewList({
  preview,
  directory,
  sources,
  onDirectory,
}: {
  preview: SiteAccessPreview
  directory?: DirectoryDraft
  sources?: SiteAccessSource[]
  onDirectory?: (d: DirectoryDraft) => void
}) {
  const source = sources?.find((s) => s.id === directory?.source)
  const column = !!(source && directory && onDirectory)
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
            {g.directory?.action === "taken" && (
              <span className="block truncate text-xs text-destructive">
                Mapped to {g.directory.taken_by}
              </span>
            )}
          </span>
          {column && (
            <Input
              aria-label={`Directory group of ${g.name}`}
              className="h-7 w-56 shrink-0 font-mono text-xs"
              placeholder={source.kind === "ldap" ? "CN=…,DC=…" : "Group"}
              value={directory.groups[rowKey(g)] ?? ""}
              onChange={(e) =>
                onDirectory({
                  ...directory,
                  groups: { ...directory.groups, [rowKey(g)]: e.target.value },
                })
              }
            />
          )}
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
