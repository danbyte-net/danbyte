import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import type { LinkProps } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { CopyPlus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ObjectPerms } from "@/lib/api"
import { defaultScope } from "@/lib/locality"
import type { Scoped } from "@/lib/locality"
import { objCan, useMe } from "@/lib/use-me"
import { useSiteOptions } from "@/lib/use-site-options"
import {
  FormCombobox,
  FormFooter,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import {
  LocalityBadge,
  PromoteToGlobalButton,
} from "@/components/locality-badge"
import { Badge } from "@/components/ui/badge"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// Shared UI for the catalogs that are local or global under enhanced site
// separation - device roles, platforms, device profiles and label templates
// (docs/access/site-separation.md#local-vs-global-catalog-entries): the
// Scope column, the Scope field of a form, and "Make a local copy" for a
// global entry a site editor can't change.

/** The Scope column: the entry's Global / Local badge. */
export function scopeColumn<T extends Scoped>(): ColumnDef<T, unknown> {
  return {
    id: "scope",
    accessorFn: (r) => r.owning_site?.name ?? "",
    header: "Scope",
    cell: ({ row }) => <LocalityBadge owningSite={row.original.owning_site} />,
    meta: {
      facet: {
        kind: "enum",
        label: "Scope",
        get: (r: T) => r.owning_site?.name ?? "",
        formatValue: (v: string) => ({
          label: v ? `Local - ${v}` : "Global",
        }),
      },
    },
  }
}

type ScopedRow = Scoped & { permissions?: ObjectPerms }

/** What the current user may do with one scoped catalog entry. */
export function useCatalogScope(row: ScopedRow | null, slug: string) {
  const { canDo, editableSites, siteSeparation } = useMe()
  const canChange = objCan(row, "change", canDo(slug, "change"))
  const canRemove = objCan(row, "delete", canDo(slug, "delete"))
  return {
    canChange,
    canRemove,
    /** Head office makes a local entry global. */
    canPromote:
      !!row?.owning_site && editableSites === "all" && canDo(slug, "change"),
    /** A global entry the user can't change but may copy to their site. */
    canCopy: copyable(row, canChange, siteSeparation && canDo(slug, "add")),
  }
}

/** A global row its reader can't change, where a local copy is the next
 * step. */
export function copyable(
  row: ScopedRow | null,
  canChange: boolean,
  canAddLocal: boolean
): boolean {
  return !!row && !row.owning_site && !canChange && canAddLocal
}

/** The Scope field of a form. Hidden while site separation is off. A site
 * editor picks among their own sites - preselected, locked when they have
 * one; head office gets Global plus every site. `locked` shows an existing
 * entry's scope read-only. */
export function ScopeField({
  value,
  onChange,
  error,
  locked = false,
}: {
  value: string | null
  onChange: (v: string | null) => void
  error?: string
  locked?: boolean
}) {
  const { siteSeparation, editableSites } = useMe()
  const sites = useSiteOptions()
  if (!siteSeparation) return null
  const hq = editableSites === "all"
  return (
    <FormCombobox
      label="Scope"
      value={value}
      onChange={onChange}
      options={sites.options.map((s) => ({
        value: s.id,
        label: `Local - ${s.name}`,
      }))}
      noneLabel={hq ? "Global" : undefined}
      placeholder={hq || locked ? "Global" : "Pick a site"}
      disabled={locked || (!hq && sites.lockedId !== null)}
      error={error}
    />
  )
}

/** A form's scope state. A new entry starts at the user's own site (head
 * office: Global); an existing entry's scope changes only through Promote
 * to global or re-homing, so `payload` is empty on edit and while
 * separation is off. */
export function useScopeState(isEdit: boolean) {
  const { siteSeparation, editableSites } = useMe()
  const initial = defaultScope(siteSeparation, editableSites)
  const [picked, setPicked] = useState<string | null | undefined>(undefined)
  // `useMe` may resolve after the form mounts; follow its default until the
  // user picks.
  const scope = picked === undefined ? initial : picked
  return {
    scope,
    setScope: (v: string | null) => setPicked(v),
    show: !isEdit && siteSeparation,
    payload:
      !isEdit && siteSeparation ? { owning_site_id: scope } : ({} as const),
  }
}

/** A detail hero's scope chips: Global / Local, "Read only" when the
 * reader can't change this entry, and head office's Promote to global.
 * Nothing while separation is off. */
export function ScopeBadges({
  row,
  slug,
  promoteUrl,
  invalidate,
}: {
  row: ScopedRow & { name: string }
  slug: string
  /** POST endpoint, e.g. `/api/device-roles/<id>/promote/`. */
  promoteUrl: string
  invalidate: readonly (readonly unknown[])[]
}) {
  const { siteSeparation } = useMe()
  const scope = useCatalogScope(row, slug)
  if (!siteSeparation) return null
  return (
    <>
      <LocalityBadge owningSite={row.owning_site} />
      {!scope.canChange && (
        <Badge
          variant="outline"
          className="text-[11px] font-normal text-muted-foreground"
        >
          Read only
        </Badge>
      )}
      {scope.canPromote && (
        <PromoteToGlobalButton
          url={promoteUrl}
          name={row.name}
          invalidate={invalidate}
        />
      )}
    </>
  )
}

interface CopySite {
  id: string
  name: string
  name_suggestion: string
}

export interface LocalCopyProps {
  /** List endpoint, e.g. `/api/device-roles/`. */
  endpoint: string
  entry: { id: string; name: string }
  /** Where the copy opens, e.g. "/device-roles/$id"; omit to stay. */
  detailTo?: LinkProps["to"]
  /** Query keys refreshed after copying. */
  invalidate: readonly (readonly unknown[])[]
}

/** "Make a local copy" - in a detail page's action ribbon. */
export function LocalCopyButton(props: LocalCopyProps) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        <CopyPlus className="h-3.5 w-3.5" />
        Make a local copy
      </Button>
      {open && <LocalCopyDialog {...props} onClose={() => setOpen(false)} />}
    </>
  )
}

/** The same, icon-sized, for a list row where Edit would be. */
export function LocalCopyRowButton(props: LocalCopyProps) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            size="sm"
            variant="ghost"
            className="h-7 px-1.5 text-muted-foreground hover:text-primary"
            aria-label="Make a local copy"
            onClick={() => setOpen(true)}
          >
            <CopyPlus className="h-3.5 w-3.5" />
          </Button>
        </TooltipTrigger>
        <TooltipContent variant="panel">
          Global - make a local copy
        </TooltipContent>
      </Tooltip>
      {open && <LocalCopyDialog {...props} onClose={() => setOpen(false)} />}
    </>
  )
}

export function LocalCopyDialog({
  endpoint,
  entry,
  detailTo,
  invalidate,
  onClose,
}: LocalCopyProps & { onClose: () => void }) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const sites = useQuery({
    queryKey: ["local-copy-sites", endpoint, entry.id],
    queryFn: () =>
      api<{ results: CopySite[] }>(`${endpoint}${entry.id}/copy-sites/`),
  })
  const list = sites.data?.results ?? []
  const [picked, setPicked] = useState<string | null>(null)
  const [name, setName] = useState<string | null>(null)
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  // The first site the user may add at is preselected.
  const siteId = picked ?? (list.length > 0 ? list[0].id : null)
  const site = list.find((s) => s.id === siteId)
  const shownName = name ?? site?.name_suggestion ?? ""

  const copy = useMutation({
    mutationFn: () =>
      api<{ id: string; name: string }>(`${endpoint}${entry.id}/copy/`, {
        method: "POST",
        body: JSON.stringify({ site_id: siteId, name: shownName.trim() }),
      }),
    onSuccess: (r) => {
      for (const key of invalidate)
        qc.invalidateQueries({ queryKey: key as unknown[] })
      toast.success(`Created ${r.name}`)
      onClose()
      if (detailTo) void nav({ to: detailTo, params: { id: r.id } as never })
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="sm">
        <DialogHeader>
          <DialogTitle>Make a local copy</DialogTitle>
          <DialogDescription>
            {entry.name} is global. Your site changes its own copy.
          </DialogDescription>
        </DialogHeader>
        {sites.isLoading ? (
          <Loading />
        ) : sites.isError ? (
          <QueryError error={sites.error} />
        ) : list.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            No site you may add entries at.
          </p>
        ) : (
          <form
            className="grid gap-3"
            onSubmit={(e) => {
              e.preventDefault()
              reset()
              copy.mutate()
            }}
          >
            <FormCombobox
              label="Site"
              value={siteId}
              onChange={(v) => {
                setPicked(v)
                setName(null)
              }}
              options={list.map((s) => ({ value: s.id, label: s.name }))}
              disabled={list.length === 1}
              error={fieldErrors.site_id}
            />
            <FormText
              label="Name"
              value={shownName}
              onChange={setName}
              error={fieldErrors.name}
            />
            <FormFooter
              onCancel={onClose}
              submitting={copy.isPending}
              submitLabel="Copy"
              submittingLabel="Copying…"
              disabled={!siteId || !shownName.trim()}
            />
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
