import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import { ArrowRightLeft, CopyPlus, GitMerge } from "lucide-react"
import { toast } from "sonner"

import { api, ApiError } from "@/lib/api"
import type {
  TypeCopyChange,
  TypeCopyConflict,
  TypeCopyDiff,
  TypeCopyMember,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import {
  FormCheckbox,
  FormCombobox,
  FormFooter,
  FormSelect,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { CheckList } from "@/components/forms/check-list"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"

// Local copies of global device and module types
// (docs/dcim/device-catalog.md#local-copies): copy to a site, what a copy
// changed from its origin, merge back, and moving devices or modules
// between a type and its copy.

export type TypeKind = "device-types" | "module-types"

interface NamedRef {
  id: string
  name: string
}

const route = (kind: TypeKind) =>
  kind === "device-types" ? "/device-types/$id" : "/module-types/$id"

const member = (kind: TypeKind, n: number) =>
  kind === "device-types"
    ? `${n} device${n === 1 ? "" : "s"}`
    : `${n} module${n === 1 ? "" : "s"}`

function invalidateTypes(
  qc: ReturnType<typeof useQueryClient>,
  kind: TypeKind
) {
  const one = kind === "device-types" ? "device-type" : "module-type"
  qc.invalidateQueries({ queryKey: [kind] })
  qc.invalidateQueries({ queryKey: [one] })
  qc.invalidateQueries({ queryKey: ["type-copy"] })
}

/** The first message of a refused request, with a move's reasons. */
function refusal(err: unknown): { message: string; problems: string[] } {
  if (err instanceof ApiError) {
    const body = err.body as Record<string, unknown> | null
    const problems = Array.isArray(body?.problems)
      ? (body.problems as string[])
      : []
    if (body && typeof body === "object") {
      for (const [k, v] of Object.entries(body)) {
        if (k === "problems") continue
        if (typeof v === "string") return { message: v, problems }
        if (Array.isArray(v) && typeof v[0] === "string")
          return { message: v[0], problems }
      }
    }
    return { message: err.message, problems }
  }
  return { message: String(err), problems: [] }
}

// ── copy to a site ──────────────────────────────────────────────────────────

interface CopySite {
  id: string
  name: string
  name_suggestion: string
}

export function CopyToSiteButton({
  kind,
  type,
}: {
  kind: TypeKind
  type: NamedRef
}) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button
        writes="POST /api/{}/{}/copy/"
        size="sm"
        variant="outline"
        onClick={() => setOpen(true)}
      >
        <CopyPlus className="h-3.5 w-3.5" />
        Copy to site
      </Button>
      {open && (
        <CopyToSiteDialog
          kind={kind}
          type={type}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

export function CopyToSiteDialog({
  kind,
  type,
  onClose,
}: {
  kind: TypeKind
  type: NamedRef
  onClose: () => void
}) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const sites = useQuery({
    queryKey: ["type-copy", "sites", kind, type.id],
    queryFn: () =>
      api<{ results: CopySite[] }>(`/api/${kind}/${type.id}/copy-sites/`),
  })
  const list = sites.data?.results ?? []
  const [picked, setPicked] = useState<string | null>(null)
  const [name, setName] = useState<string | null>(null)
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  // One site: it is the site. Several: the person picks.
  const siteId = picked ?? (list.length === 1 ? list[0].id : null)
  const site = list.find((s) => s.id === siteId)
  const shownName = name ?? site?.name_suggestion ?? ""

  const copy = useMutation({
    mutationFn: () =>
      api<{ id: string; name: string }>(`/api/${kind}/${type.id}/copy/`, {
        method: "POST",
        body: JSON.stringify({ site_id: siteId, name: shownName }),
      }),
    onSuccess: (r) => {
      invalidateTypes(qc, kind)
      toast.success(`Copied to ${site?.name ?? "site"}`)
      onClose()
      void nav({ to: route(kind), params: { id: r.id } })
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Copy to site</DialogTitle>
          <DialogDescription>{type.name}</DialogDescription>
        </DialogHeader>
        {sites.isLoading ? (
          <Loading />
        ) : sites.isError ? (
          <QueryError error={sites.error} />
        ) : list.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            No site you may add types at.
          </p>
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault()
              reset()
              copy.mutate()
            }}
          >
            <FormCombobox
              label="Site"
              required
              value={siteId}
              onChange={(v) => {
                setPicked(v)
                setName(null)
              }}
              options={list.map((s) => ({ value: s.id, label: s.name }))}
              placeholder="Pick a site"
              disabled={list.length === 1}
              error={fieldErrors.site_id}
            />
            <FormText
              label="Name"
              required
              value={shownName}
              onChange={setName}
              error={fieldErrors.name}
            />
            <FormFooter
              writes="POST /api/{}/{}/copy/"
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

/** "Copy of <origin>" in a copy's hero. */
export function CopyOfBadge({
  kind,
  origin,
}: {
  kind: TypeKind
  origin: NamedRef
}) {
  return (
    <Badge variant="outline" className="text-[11px] font-normal" asChild>
      <Link to={route(kind)} params={{ id: origin.id }}>
        Copy of {origin.name}
      </Link>
    </Badge>
  )
}

// ── what a copy changed ────────────────────────────────────────────────────

/** A field or template value as short text. */
export function showValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "-"
  if (typeof v === "boolean") return v ? "Yes" : "No"
  if (Array.isArray(v)) return v.length ? v.map(showValue).join(", ") : "-"
  if (typeof v === "object") {
    const s = JSON.stringify(v)
    return s.length > 60 ? `${s.slice(0, 59)}…` : s
  }
  return String(v)
}

const CHANGE_LABEL = { added: "Added", removed: "Removed", changed: "Changed" }

function ChangeTable({
  rows,
  conflicts,
  beforeLabel,
  afterLabel,
  empty,
}: {
  empty?: string
  rows: TypeCopyChange[]
  conflicts: Set<string>
  beforeLabel: string
  afterLabel: string
}) {
  return (
    <SimpleTable
      data={rows}
      getRowKey={(r) => r.key}
      empty={empty}
      columns={[
        {
          id: "change",
          header: "Change",
          className: "w-28",
          cell: (r) => (
            <span className="flex gap-1">
              <Badge
                variant={r.change === "removed" ? "destructive" : "secondary"}
              >
                {CHANGE_LABEL[r.change]}
              </Badge>
              {conflicts.has(r.key) && (
                <Badge variant="warning">Conflict</Badge>
              )}
            </span>
          ),
        },
        {
          id: "what",
          header: "What",
          flex: true,
          cell: (r) => (
            <span className="whitespace-nowrap">
              {r.label}
              {r.name && <span className="ml-1 font-mono">{r.name}</span>}
            </span>
          ),
        },
        {
          id: "before",
          header: beforeLabel,
          className: "whitespace-nowrap",
          cell: (r) =>
            r.kind === "field" ? (
              <span className="text-muted-foreground">
                {showValue(r.before)}
              </span>
            ) : r.change === "changed" ? (
              <span className="grid text-muted-foreground">
                {r.attrs?.map((a) => (
                  <span key={a.field}>
                    {a.field}: {showValue(a.before)}
                  </span>
                ))}
              </span>
            ) : null,
        },
        {
          id: "after",
          header: afterLabel,
          className: "whitespace-nowrap",
          cell: (r) =>
            r.kind === "field" ? (
              showValue(r.after)
            ) : r.change === "changed" ? (
              <span className="grid">
                {r.attrs?.map((a) => (
                  <span key={a.field}>
                    {a.field}: {showValue(a.after)}
                  </span>
                ))}
              </span>
            ) : null,
        },
      ]}
    />
  )
}

export function useCopyDiff(kind: TypeKind, id: string, enabled = true) {
  return useQuery({
    queryKey: ["type-copy", "diff", kind, id],
    queryFn: () => api<TypeCopyDiff>(`/api/${kind}/${id}/copy-diff/`),
    enabled,
  })
}

/** A copy's Overview section: what it changed from its origin, and what the
 * origin changed since. Head office merges it back from here. */
export function CopyChangesCard({
  kind,
  type,
  memberCount,
}: {
  kind: TypeKind
  type: NamedRef & { copied_from: NamedRef }
  memberCount: number
}) {
  const { canDo, editableSites } = useMe()
  const slug = kind === "device-types" ? "devicetype" : "moduletype"
  const canMerge = editableSites === "all" && canDo(slug, "change")
  const [merging, setMerging] = useState(false)
  const q = useCopyDiff(kind, type.id)
  const d = q.data
  const conflicts = new Set((d?.conflicts ?? []).map((c) => c.key))
  return (
    <div className="grid gap-6">
      <Section
        title="Changes from origin"
        count={d?.local.length}
        badge={
          d?.origin_updated && <Badge variant="warning">Origin updated</Badge>
        }
        actions={
          canMerge &&
          d && (
            <Button
              writes="POST /api/{}/{}/merge/"
              size="sm"
              variant="outline"
              disabled={d.local.length === 0}
              onClick={() => setMerging(true)}
            >
              <GitMerge className="h-3.5 w-3.5" />
              Merge back
            </Button>
          )
        }
      >
        {q.isLoading ? (
          <Loading />
        ) : q.isError ? (
          <QueryError error={q.error} />
        ) : d ? (
          <ChangeTable
            rows={d.local}
            conflicts={conflicts}
            beforeLabel={type.copied_from.name}
            afterLabel="This copy"
            empty={`Same as ${type.copied_from.name}`}
          />
        ) : null}
      </Section>
      {d && d.origin_changes.length > 0 && (
        <Section title="Origin since the copy" count={d.origin_changes.length}>
          <ChangeTable
            rows={d.origin_changes}
            conflicts={conflicts}
            beforeLabel="At copy"
            afterLabel={type.copied_from.name}
          />
        </Section>
      )}
      {merging && d && (
        <MergeBackDialog
          kind={kind}
          copy={type}
          origin={type.copied_from}
          conflicts={d.conflicts}
          memberCount={memberCount}
          onClose={() => setMerging(false)}
        />
      )}
    </div>
  )
}

// ── merge back ──────────────────────────────────────────────────────────────

interface MergePreview {
  apply: TypeCopyChange[]
  missing: string[]
  conflicts: TypeCopyConflict[]
}

export function MergeBackDialog({
  kind,
  copy,
  origin,
  conflicts,
  memberCount,
  onClose,
}: {
  kind: TypeKind
  copy: NamedRef
  origin: NamedRef
  conflicts: TypeCopyConflict[]
  memberCount: number
  onClose: () => void
}) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const [choices, setChoices] = useState<Record<string, string>>({})
  const [move, setMove] = useState(false)
  const [remove, setRemove] = useState(false)
  const preview = useQuery({
    queryKey: ["type-copy", "merge", kind, copy.id, choices],
    queryFn: () =>
      api<MergePreview>(`/api/${kind}/${copy.id}/merge/`, {
        method: "POST",
        body: JSON.stringify({ dry_run: true, choices }),
      }),
    retry: false,
  })
  const missing = preview.data?.missing.length ?? conflicts.length
  const removable = memberCount === 0 || move

  const merge = useMutation({
    mutationFn: () =>
      api<{ applied: number; moved: number; deleted: boolean }>(
        `/api/${kind}/${copy.id}/merge/`,
        {
          method: "POST",
          body: JSON.stringify({
            choices,
            move,
            delete_copy: remove && removable,
          }),
        }
      ),
    onSuccess: (r) => {
      invalidateTypes(qc, kind)
      toast.success(`Merged into ${origin.name}`)
      onClose()
      if (r.deleted) void nav({ to: route(kind), params: { id: origin.id } })
    },
    onError: (e) => apiErrorToast(e),
  })

  const applied = preview.data?.apply.length ?? 0
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>Merge back</DialogTitle>
          <DialogDescription>
            {copy.name} into {origin.name}
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            merge.mutate()
          }}
        >
          {conflicts.length > 0 && (
            <div className="grid gap-3">
              {conflicts.map((c) => (
                <FormSelect
                  key={c.key}
                  label={c.name ? `${c.label} ${c.name}` : c.label}
                  value={choices[c.key] ?? null}
                  onChange={(v) =>
                    setChoices((prev) => {
                      const next = { ...prev }
                      if (v) next[c.key] = v
                      else delete next[c.key]
                      return next
                    })
                  }
                  options={[
                    {
                      value: "local",
                      label: `This copy: ${showValue(c.local)}`,
                    },
                    {
                      value: "origin",
                      label: `${origin.name}: ${showValue(c.origin)}`,
                    },
                  ]}
                  placeholder="Pick a side"
                />
              ))}
            </div>
          )}
          {preview.isLoading ? (
            <Loading />
          ) : preview.isError ? (
            <QueryError error={preview.error} />
          ) : (
            <p className="text-xs text-muted-foreground">
              {applied} change{applied === 1 ? "" : "s"} to {origin.name}
            </p>
          )}
          {memberCount > 0 && (
            <FormCheckbox
              label={`Move ${member(kind, memberCount)} to ${origin.name}`}
              checked={move}
              onChange={setMove}
            />
          )}
          <FormCheckbox
            label="Delete this copy"
            checked={remove && removable}
            onChange={setRemove}
            disabled={!removable}
          />
          <FormFooter
            writes="POST /api/{}/{}/merge/"
            onCancel={onClose}
            submitting={merge.isPending}
            submitLabel="Merge"
            submittingLabel="Merging…"
            disabled={!preview.data || missing > 0}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

// ── moving devices or modules ──────────────────────────────────────────────

/** "Move to…" between a type and its local copies: shown when there is
 * somewhere to move to. */
export function MoveMembersButton({
  kind,
  type,
  origin,
}: {
  kind: TypeKind
  type: NamedRef
  /** The copy's origin; for a global type, its copies are fetched. */
  origin: NamedRef | null
}) {
  const [open, setOpen] = useState(false)
  const copies = useQuery({
    queryKey: ["type-copy", "copies", kind, type.id],
    queryFn: () =>
      api<{ results: (NamedRef & { owning_site: NamedRef | null })[] }>(
        `/api/${kind}/${type.id}/copies/`
      ),
    enabled: !origin,
  })
  const targets: MoveTarget[] = origin
    ? [origin]
    : (copies.data?.results ?? []).map((c) => ({
        id: c.id,
        name: c.name,
        siteId: c.owning_site?.id,
      }))
  if (targets.length === 0) return null
  return (
    <>
      <Button
        writes="POST /api/{}/{}/copy/"
        size="sm"
        variant="outline"
        onClick={() => setOpen(true)}
      >
        <ArrowRightLeft className="h-3.5 w-3.5" />
        Move to…
      </Button>
      {open && (
        <MoveMembersDialog
          kind={kind}
          source={type}
          targets={targets}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  )
}

/** A type to move to; a local copy takes only its own site's rows. */
interface MoveTarget extends NamedRef {
  siteId?: string
}

export function MoveMembersDialog({
  kind,
  source,
  targets,
  onClose,
}: {
  kind: TypeKind
  source: NamedRef
  targets: MoveTarget[]
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [to, setTo] = useState<string | null>(
    targets.length === 1 ? targets[0].id : null
  )
  const [picked, setPicked] = useState<string[]>([])
  const [refused, setRefused] = useState<{
    message: string
    problems: string[]
  } | null>(null)
  const members = useQuery({
    queryKey: ["type-copy", "members", kind, source.id],
    queryFn: () =>
      api<{ results: TypeCopyMember[] }>(`/api/${kind}/${source.id}/members/`),
  })
  const path = kind === "device-types" ? "move-devices" : "move-modules"
  const target = targets.find((t) => t.id === to)
  const rows = (members.data?.results ?? []).filter(
    (m) => m.can_change && (!target?.siteId || m.site?.id === target.siteId)
  )

  const move = useMutation({
    mutationFn: () =>
      api<{ moved: number }>(`/api/${kind}/${source.id}/${path}/`, {
        method: "POST",
        body: JSON.stringify({ to, ids: picked }),
      }),
    onSuccess: (r) => {
      invalidateTypes(qc, kind)
      qc.invalidateQueries({ queryKey: ["devices"] })
      qc.invalidateQueries({ queryKey: ["embedded-devices"] })
      toast.success(`Moved ${member(kind, r.moved)} to ${target?.name ?? ""}`)
      onClose()
    },
    onError: (e) => setRefused(refusal(e)),
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>Move to another type</DialogTitle>
          <DialogDescription>{source.name}</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            setRefused(null)
            move.mutate()
          }}
        >
          <FormCombobox
            label="To"
            required
            value={to}
            onChange={(v) => {
              setTo(v)
              setPicked([])
              setRefused(null)
            }}
            options={targets.map((t) => ({ value: t.id, label: t.name }))}
            placeholder="Pick a type"
            disabled={targets.length === 1}
          />
          {members.isLoading ? (
            <Loading />
          ) : members.isError ? (
            <QueryError error={members.error} />
          ) : (
            <div className="grid gap-2">
              <div className="flex items-center justify-between text-xs">
                <span className="text-muted-foreground">
                  {picked.length} of {rows.length}
                </span>
                <Button
                  type="button"
                  variant="link"
                  size="sm"
                  className="h-auto p-0"
                  onClick={() =>
                    setPicked(
                      picked.length === rows.length ? [] : rows.map((r) => r.id)
                    )
                  }
                >
                  {picked.length === rows.length ? "None" : "All"}
                </Button>
              </div>
              <CheckList
                options={rows.map((r) => ({
                  value: r.id,
                  label: r.name,
                  hint: r.site?.name,
                }))}
                value={picked}
                onChange={setPicked}
                empty={`No ${kind === "device-types" ? "devices" : "modules"} you may change.`}
              />
            </div>
          )}
          {refused && (
            <div className="grid gap-0.5 text-xs text-destructive">
              <span>{refused.message}</span>
              {refused.problems.map((p) => (
                <span key={p}>{p}</span>
              ))}
            </div>
          )}
          <FormFooter
            writes="POST /api/{}/{}/{}/"
            onCancel={onClose}
            submitting={move.isPending}
            submitLabel={`Move ${picked.length || ""}`.trim()}
            submittingLabel="Moving…"
            disabled={!to || picked.length === 0}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** A global type's local copies the reader can see, on its Overview. */
export function LocalCopiesSection({
  kind,
  type,
}: {
  kind: TypeKind
  type: NamedRef
}) {
  const q = useQuery({
    queryKey: ["type-copy", "copies", kind, type.id],
    queryFn: () =>
      api<{ results: (NamedRef & { owning_site: NamedRef | null })[] }>(
        `/api/${kind}/${type.id}/copies/`
      ),
  })
  const rows = q.data?.results ?? []
  if (rows.length === 0) return null
  return (
    <Section title="Local copies" count={rows.length}>
      <SimpleTable
        data={rows}
        getRowKey={(r) => r.id}
        columns={[
          {
            id: "name",
            header: "Name",
            flex: true,
            cell: (r) => (
              <Link to={route(kind)} params={{ id: r.id }} className="link">
                {r.name}
              </Link>
            ),
          },
          {
            id: "site",
            header: "Site",
            cell: (r) =>
              r.owning_site ? (
                <Link
                  to="/sites/$id"
                  params={{ id: r.owning_site.id }}
                  className="link whitespace-nowrap"
                >
                  {r.owning_site.name}
                </Link>
              ) : (
                <Badge variant="secondary">Global</Badge>
              ),
          },
        ]}
      />
    </Section>
  )
}
