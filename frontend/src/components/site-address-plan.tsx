import { useMemo, useRef, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Prefix,
  SitePlan,
  SitePlanBlock,
  SitePlanChild,
  SitePlanGapRow,
  SitePlanPrefixRow,
} from "@/lib/api"
import { useSaveObject } from "@/lib/save-object"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { UtilCell } from "@/components/cells/util-cell"
import { EmptyState } from "@/components/empty-state"
import { Field, FormFooter, FormText, useFieldErrors } from "@/components/forms"
import { Loading } from "@/components/loading"
import {
  PREFIX_ROLE_KEYS,
  PrefixRoleSelect,
  usePrefixRoleOptions,
  withCurrentRole,
} from "@/components/prefix-role-select"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { InfoTip } from "@/components/ui/info-tip"
import { Input } from "@/components/ui/input"
import { Section } from "@/components/ui/section"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

// A site's address plan (docs/features/prefix-crud.md#address-plan): its
// top-level blocks, what each is split into and for what, and the space
// nothing takes yet. Labels and splits go through the prefix API, so the
// server's site and role rules apply as on the prefix form.

type Row =
  | (SitePlanPrefixRow & { depth: 0 | 1; block: SitePlanBlock })
  | (SitePlanGapRow & { depth: 1; block: SitePlanBlock })

export interface AddTarget {
  parent: SitePlanPrefixRow
  /** A gap row's space: the child goes inside it. */
  gap?: string
}

export function SiteAddressPlan({ siteId }: { siteId: string }) {
  const q = useQuery({
    queryKey: ["site-plan", siteId],
    queryFn: () => api<SitePlan>(`/api/prefixes/site-plan/?site=${siteId}`),
  })
  const [adding, setAdding] = useState<AddTarget | null>(null)

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const blocks = q.data?.blocks ?? []
  const more = q.data?.blocks_more ?? 0
  if (!blocks.length)
    return (
      <EmptyState title="No address blocks yet.">
        Assign or add a prefix at this site.
      </EmptyState>
    )
  return (
    <div className="space-y-6">
      {blocks.map((b) => (
        <BlockTable key={b.id} block={b} siteId={siteId} onAdd={setAdding} />
      ))}
      {more > 0 && (
        <p className="text-sm text-muted-foreground">
          and{" "}
          <Link
            to="/prefixes"
            search={{ site: siteId } as never}
            className="link"
          >
            {more.toLocaleString()} more
          </Link>
        </p>
      )}
      {adding && (
        <AddChildDialog
          target={adding}
          siteId={siteId}
          onClose={() => setAdding(null)}
        />
      )}
    </div>
  )
}

function BlockTable({
  block,
  siteId,
  onAdd,
}: {
  block: SitePlanBlock
  siteId: string
  onAdd: (t: AddTarget) => void
}) {
  const rows = useMemo<Row[]>(
    () => [
      { ...block, depth: 0, block },
      ...block.children.map((c: SitePlanChild): Row => ({
        ...c,
        depth: 1,
        block,
      })),
    ],
    [block]
  )
  const more = block.children_more + block.gaps_more
  const columns: SimpleColumn<Row>[] = [
    {
      id: "prefix",
      header: "Prefix",
      cell: (r) =>
        r.kind === "gap" ? (
          <span className="pl-5 font-mono text-[13px] text-muted-foreground">
            {r.cidr}
          </span>
        ) : (
          <span
            className={cn(
              "inline-flex items-center gap-1.5 whitespace-nowrap",
              r.depth === 1 && "pl-5"
            )}
          >
            <Link
              to="/prefixes/$id"
              params={{ id: r.id }}
              className={cn(
                "link font-mono text-[13px]",
                r.depth === 0 && "font-semibold"
              )}
            >
              {r.cidr}
            </Link>
            {r.vrf && r.depth === 0 && (
              <Badge variant="secondary" className="font-normal">
                {r.vrf.name}
              </Badge>
            )}
            {r.reserved && r.status && (
              <ColorBadge name={r.status.name} color={r.status.color} />
            )}
            {r.site && (
              <Badge variant="outline" className="font-normal">
                {r.site.name}
              </Badge>
            )}
          </span>
        ),
    },
    {
      id: "role",
      header: "Role",
      cell: (r) =>
        r.kind === "gap" ? (
          <span className="text-xs whitespace-nowrap text-muted-foreground">
            {r.whole ? "Not split" : "Free"}
          </span>
        ) : (
          <RoleCell row={r} siteId={siteId} />
        ),
    },
    {
      id: "used",
      header: "Used",
      cell: (r) =>
        r.kind === "gap" ? null : r.used_pct == null ? (
          dash
        ) : (
          <span className="inline-flex items-center gap-1">
            <UtilCell
              pct={Math.round(r.used_pct)}
              plain={r.used_by === "prefixes"}
            />
            {r.used_by === "prefixes" && (
              <InfoTip side="top">Share split into smaller prefixes.</InfoTip>
            )}
          </span>
        ),
    },
    {
      id: "free",
      header: "Largest free",
      cell: (r) =>
        r.kind === "gap" ? null : r.largest_free ? (
          <span className="num text-xs whitespace-nowrap">
            {r.largest_free}
          </span>
        ) : (
          dash
        ),
    },
    {
      id: "vlan",
      header: "VLAN",
      cell: (r) =>
        r.kind === "gap" || !r.vlan ? null : (
          <Link
            to="/vlans/$id"
            params={{ id: r.vlan.id }}
            className="link text-xs whitespace-nowrap"
          >
            {r.vlan.vlan_id} {r.vlan.name}
          </Link>
        ),
    },
    {
      id: "description",
      header: "Description",
      flex: true,
      cell: (r) =>
        r.kind === "gap" ? null : <DescriptionCell row={r} siteId={siteId} />,
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (r) => {
        if (r.kind === "gap") {
          return r.block.permissions.add_child ? (
            <Button
              size="sm"
              variant="ghost"
              className="h-7"
              onClick={() => onAdd({ parent: r.block, gap: r.cidr })}
            >
              <Plus className="h-3.5 w-3.5" /> Add
            </Button>
          ) : null
        }
        return r.permissions.add_child ? (
          <Button
            size="sm"
            variant="ghost"
            className="h-7 whitespace-nowrap"
            onClick={() => onAdd({ parent: r })}
          >
            <Plus className="h-3.5 w-3.5" /> Add child
          </Button>
        ) : null
      },
    },
  ]
  return (
    <Section
      title={<span className="font-mono normal-case">{block.cidr}</span>}
      badge={
        block.role ? (
          <ColorBadge
            name={block.role.name}
            color={block.role.color || undefined}
          />
        ) : undefined
      }
      description={
        more > 0 ? `${more.toLocaleString()} more rows not shown` : undefined
      }
    >
      <SimpleTable
        columns={columns}
        data={rows}
        getRowKey={(r) => (r.kind === "gap" ? `gap-${r.cidr}` : r.id)}
      />
    </Section>
  )
}

function usePatchPrefix(siteId: string) {
  const qc = useQueryClient()
  const saveObject = useSaveObject({ stay: true })
  const { handleApiError } = useFieldErrors()
  return useMutation({
    mutationFn: ({
      id,
      body,
    }: {
      id: string
      body: { role_id?: string | null; description?: string }
    }) =>
      saveObject<Prefix>({
        objectType: "api.prefix",
        endpoint: "/api/prefixes/",
        id,
        payload: body,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["site-plan", siteId] })
      qc.invalidateQueries({ queryKey: ["site-prefixes", siteId] })
      for (const queryKey of PREFIX_ROLE_KEYS)
        qc.invalidateQueries({ queryKey: [...queryKey] })
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })
}

function RoleCell({ row, siteId }: { row: SitePlanPrefixRow; siteId: string }) {
  const editable = row.permissions.change
  // The row's own site: a child here can belong to another one.
  const roles = usePrefixRoleOptions(row.site_id, editable)
  const patch = usePatchPrefix(siteId)
  if (!editable)
    return row.role ? (
      <ColorBadge name={row.role.name} color={row.role.color || undefined} />
    ) : (
      dash
    )
  return (
    <Combobox
      value={row.role?.id ?? null}
      onChange={(v) => patch.mutate({ id: row.id, body: { role_id: v } })}
      options={withCurrentRole(roles.data, row.role).map((r) => ({
        value: r.id,
        label: r.name,
        color: r.color,
        badge: true,
      }))}
      noneLabel="No role"
      placeholder="No role"
      aria-label={`Role of ${row.cidr}`}
      searchPlaceholder="Search roles…"
      emptyText="No prefix roles."
      disabled={patch.isPending}
      className="h-7 w-36"
    />
  )
}

function DescriptionCell({
  row,
  siteId,
}: {
  row: SitePlanPrefixRow
  siteId: string
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const patch = usePatchPrefix(siteId)
  // Enter saves and the input then blurs, which would save again.
  const settled = useRef(false)
  if (draft !== null) {
    const save = () => {
      if (settled.current) return
      settled.current = true
      if (draft.trim() === row.description) return setDraft(null)
      patch.mutate(
        { id: row.id, body: { description: draft.trim() } },
        {
          onSuccess: () => setDraft(null),
          onError: () => {
            settled.current = false
          },
        }
      )
    }
    return (
      <Input
        autoFocus
        value={draft}
        disabled={patch.isPending}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === "Enter") save()
          if (e.key === "Escape") {
            settled.current = true
            setDraft(null)
          }
        }}
        className="h-7 text-xs"
      />
    )
  }
  return (
    <span className="group inline-flex min-w-0 items-center gap-1">
      <span className="line-clamp-1 text-xs text-muted-foreground">
        {row.description || (row.permissions.change ? "" : "-")}
      </span>
      {row.permissions.change && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              size="sm"
              variant="ghost"
              aria-label="Edit description"
              className="h-6 px-1 text-muted-foreground opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
              onClick={() => {
                settled.current = false
                setDraft(row.description)
              }}
            >
              <Pencil className="h-3 w-3" />
            </Button>
          </TooltipTrigger>
          <TooltipContent variant="panel">Edit description</TooltipContent>
        </Tooltip>
      )}
    </span>
  )
}

/** Prefix lengths a child of `parent` may take, inside a gap of `gapLen` when
 * one was picked: sixteen sizes from the largest that fits. */
export function childLengths(
  parent: Pick<SitePlanPrefixRow, "family" | "prefixlen">,
  gapLen: number | null
): number[] {
  const width = parent.family === 4 ? 32 : 128
  const first = Math.max(parent.prefixlen + 1, gapLen ?? 0)
  const last = Math.min(width, first + 15)
  return Array.from(
    { length: Math.max(0, last - first + 1) },
    (_, i) => first + i
  )
}

export function AddChildDialog({
  target,
  siteId,
  onClose,
}: {
  target: AddTarget
  siteId: string
  onClose: () => void
}) {
  const { parent, gap } = target
  const qc = useQueryClient()
  const saveObject = useSaveObject({ stay: true })
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const gapLen = gap ? Number(gap.split("/")[1]) : null
  const lengths = childLengths(parent, gapLen)
  const [length, setLength] = useState<number>(lengths[0])
  const [roleId, setRoleId] = useState<string | null>(null)
  const [description, setDescription] = useState("")
  const [cidr, setCidr] = useState<string | null>(null)

  // The next free block of the chosen length: inside the gap when one was
  // picked, else anywhere in the parent.
  const next = useQuery({
    queryKey: ["prefix-next-free", parent.id, length, gap ?? ""],
    queryFn: () => {
      const qs = new URLSearchParams({
        within: parent.id,
        length: String(length),
        limit: "1",
      })
      if (gap) qs.set("scope", gap)
      return api<{ cidr: string }[]>(`/api/prefixes/available/?${qs}`)
    },
  })
  const suggested = next.data?.[0]?.cidr ?? ""
  const value = cidr ?? suggested

  const create = useMutation({
    mutationFn: () =>
      saveObject<Prefix>({
        objectType: "api.prefix",
        endpoint: "/api/prefixes/",
        payload: {
          cidr: value.trim(),
          vrf_id: parent.vrf?.id ?? null,
          site_id: siteId,
          role_id: roleId,
          description: description.trim(),
        },
      }),
    onSuccess: (p) => {
      toast.success(`Created ${p.cidr}`)
      qc.invalidateQueries({ queryKey: ["site-plan", siteId] })
      qc.invalidateQueries({ queryKey: ["site-prefixes", siteId] })
      qc.invalidateQueries({ queryKey: ["prefix-next-free"] })
      qc.invalidateQueries({ queryKey: ["prefix-space-map"] })
      for (const queryKey of PREFIX_ROLE_KEYS)
        qc.invalidateQueries({ queryKey: [...queryKey] })
      onClose()
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="sm">
        <DialogHeader>
          <DialogTitle>Add child of {parent.cidr}</DialogTitle>
        </DialogHeader>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault()
            reset()
            create.mutate()
          }}
        >
          <Field label="Size">
            <Combobox
              value={String(length)}
              onChange={(v) => {
                if (!v) return
                setLength(Number(v))
                setCidr(null)
              }}
              options={lengths.map((n) => ({
                value: String(n),
                label: `/${n}`,
              }))}
              searchPlaceholder="Search sizes…"
              emptyText="No sizes."
            />
          </Field>
          <FormText
            label="Prefix"
            mono
            value={value}
            onChange={setCidr}
            placeholder={next.isLoading ? "Finding free space…" : "No room"}
            error={fieldErrors.cidr}
          />
          <PrefixRoleSelect
            siteId={siteId}
            value={roleId}
            onChange={setRoleId}
            error={fieldErrors.role_id}
          />
          <FormText
            label="Description"
            value={description}
            onChange={setDescription}
            error={fieldErrors.description}
          />
          <FormFooter
            onCancel={onClose}
            submitting={create.isPending}
            submitLabel="Create"
            submittingLabel="Creating…"
            disabled={!value.trim()}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
