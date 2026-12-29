import { useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Plus } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { refreshPrefixes } from "@/lib/refresh-prefixes"
import type { Prefix, SitePlan, SitePlanPrefixRow } from "@/lib/api"
import { useSaveObject } from "@/lib/save-object"
import { siteStretches } from "@/lib/site-plan"
import type { PlanRow, Segment, Stretch } from "@/lib/site-plan"
import { ColorBadge } from "@/components/cells/color-badge"
import { dash } from "@/components/cells/dash"
import { UtilCell } from "@/components/cells/util-cell"
import { EmptyState } from "@/components/empty-state"
import { Field, FormFooter, FormText, useFieldErrors } from "@/components/forms"
import { Loading } from "@/components/loading"
import {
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
import { cn, cssColor } from "@/lib/utils"

// A site's address plan (docs/features/prefix-crud.md#address-plan): each
// stretch of its address space as a slim bar, and under it what the space is
// split into and for what. Labels and splits go through the prefix API, so
// the server's site and role rules apply as on the prefix form.

interface AddTarget {
  parent: SitePlanPrefixRow
  /** A free row's space: the child goes inside it. */
  gap?: string
}
type OnAdd = (t: AddTarget) => void

export function SiteAddressPlan({ siteId }: { siteId: string }) {
  const q = useQuery({
    queryKey: ["site-plan", siteId],
    queryFn: () => api<SitePlan>(`/api/prefixes/site-plan/?site=${siteId}`),
  })
  const [adding, setAdding] = useState<AddTarget | null>(null)
  const plan = q.data
  const stretches = useMemo(() => (plan ? siteStretches(plan) : []), [plan])

  if (q.isError) return <QueryError error={q.error} />
  if (!plan) return <Loading />
  if (!plan.blocks.length)
    return (
      <EmptyState title="No address blocks yet.">
        Assign or add a prefix at this site.
      </EmptyState>
    )
  return (
    <div className="space-y-6">
      {/* One stretch says it all in its heading. */}
      {stretches.length > 1 && <Totals plan={plan} />}
      {stretches.map((s) => (
        <StretchView
          key={s.key}
          stretch={s}
          vlans={plan.blocks.some((b) =>
            [b, ...b.children].some((r) => r.kind === "prefix" && r.vlan)
          )}
          onAdd={setAdding}
        />
      ))}
      {plan.blocks_more > 0 && (
        <p className="text-sm text-muted-foreground">
          and{" "}
          <Link
            to="/prefixes"
            search={{ site: siteId } as never}
            className="link"
          >
            {plan.blocks_more.toLocaleString()} more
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

/** The plan over the page it was asked from, with the way to the site's own. */
export function SiteAddressPlanDialog({
  site,
  onClose,
}: {
  site: { id: string; name: string }
  onClose: () => void
}) {
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="6xl"
        aria-describedby={undefined}
        className="flex max-h-[85vh] flex-col overflow-hidden [--plan-bg:var(--popover)] [--plan-top:0px]"
      >
        <DialogHeader>
          <DialogTitle className="flex items-baseline gap-3">
            {site.name} address plan
            <Link
              to="/sites/$id"
              params={{ id: site.id }}
              search={{ tab: "prefixes", view: "plan" } as never}
              className="link text-xs font-normal text-muted-foreground"
            >
              Open full page
            </Link>
          </DialogTitle>
        </DialogHeader>
        {/* Only the plan scrolls: the title and the close button stay. */}
        <div className="-mx-6 -mb-6 min-h-0 overflow-y-auto overscroll-contain px-6 pb-6">
          <SiteAddressPlan siteId={site.id} />
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** The whole site added up, blocks past the listed ones included. */
function Totals({ plan }: { plan: SitePlan }) {
  return (
    <div className="space-y-1 text-xs text-muted-foreground">
      {plan.totals.map((t) => (
        <p key={t.family} className="num flex gap-4 whitespace-nowrap">
          {plan.totals.length > 1 && <span>IPv{t.family}</span>}
          {t.size && <span>{t.size}</span>}
          {t.split_pct != null && <span>{Math.round(t.split_pct)}% split</span>}
          {t.free && <span>{t.free} free</span>}
          {t.reserved && <span>{t.reserved} reserved</span>}
        </p>
      ))}
    </div>
  )
}

/** Dims the segments that are not `key` or inside it, and marks its row. Set
 * on the elements: a plan of hundreds of rows must not render again for every
 * one the pointer passes. */
function highlight(root: HTMLElement, key: string | undefined) {
  for (const el of root.querySelectorAll<HTMLElement>("[data-path]"))
    el.toggleAttribute(
      "data-dim",
      !!key && !el.dataset.path!.split(" ").includes(key)
    )
  for (const el of root.querySelectorAll<HTMLElement>("[data-row]"))
    el.toggleAttribute("data-hot", !!key && el.dataset.row === key)
}

function StretchView({
  stretch: { group, only, rows, segments, width, more },
  vlans,
  onAdd,
}: {
  stretch: Stretch
  vlans: boolean
  onAdd: OnAdd
}) {
  const ref = useRef<HTMLDivElement>(null)
  const point = (target: EventTarget) => {
    const el = (target as HTMLElement).closest<HTMLElement>(
      "[data-row], [data-path]"
    )
    if (ref.current)
      highlight(
        ref.current,
        el?.dataset.row ?? el?.dataset.path?.split(" ").at(-1)
      )
  }
  const clear = () => ref.current && highlight(ref.current, undefined)
  const goTo = (key: string) =>
    ref.current
      ?.querySelector<HTMLElement>(`[data-row="${key}"] :is(a, button)`)
      ?.focus()
  const leafUse =
    only && !only.empty && only.used_by === "addresses" ? only.used_pct : null
  return (
    <div
      ref={ref}
      onPointerOver={(e) => point(e.target)}
      onPointerLeave={clear}
      onFocus={(e) => point(e.target)}
      onBlur={clear}
    >
      {/* The bar stays in sight over the rows it lights up for. A page's
          scroll area has 1.5rem of padding, which sticking counts from. */}
      <div className="sticky top-(--plan-top,-1.5rem) z-20 bg-(--plan-bg,var(--background)) pt-1 pb-3">
        <Section
          title={
            <span
              data-row={only?.id}
              className="flex items-center gap-2 font-mono text-[13px] font-medium tracking-normal normal-case"
            >
              {only ? (
                <Link
                  to="/prefixes/$id"
                  params={{ id: only.id }}
                  className="link"
                >
                  {only.cidr}
                </Link>
              ) : (
                `${group.first} - ${group.last}`
              )}
            </span>
          }
          badge={
            <>
              {group.vrf && (
                <Badge variant="secondary" className="font-normal">
                  {group.vrf.name}
                </Badge>
              )}
              {only && <DescriptionCell row={only} />}
              {only?.reserved ? (
                <ReservedPill row={only} />
              ) : (
                only && <RoleCell row={only} placeholder="No role" />
              )}
            </>
          }
          actions={
            <>
              <span className="num text-xs whitespace-nowrap text-muted-foreground">
                {leafUse != null
                  ? `${Math.round(leafUse)}% used`
                  : group.free && `${group.free} free`}
              </span>
              {only?.permissions.add_child && (
                <AddButton onClick={() => onAdd({ parent: only })}>
                  Add child
                </AddButton>
              )}
            </>
          }
        >
          <div
            role="group"
            aria-label={`What ${only?.cidr ?? `${group.first} - ${group.last}`} is split into`}
            className="relative h-2.5 overflow-hidden rounded-[3px] bg-muted"
            style={{ width: `${width}%` }}
          >
            {segments.map((s) => (
              <BarSegment
                key={s.path.join() + s.label}
                segment={s}
                onClick={() =>
                  s.add
                    ? onAdd({ parent: s.add.block, gap: s.add.cidr })
                    : goTo(s.path.at(-1)!)
                }
              />
            ))}
          </div>
        </Section>
      </div>
      {rows.length > 0 && (
        <div>
          <PlanTable rows={rows} indented={!only} vlans={vlans} onAdd={onAdd} />
        </div>
      )}
      {(more.prefixes > 0 || more.free > 0) && (
        <p className="mt-1.5 text-xs text-muted-foreground">
          Not shown:{" "}
          {[
            more.prefixes && `${more.prefixes.toLocaleString()} prefixes`,
            more.free && `${more.free.toLocaleString()} free`,
          ]
            .filter(Boolean)
            .join(", ")}
        </p>
      )}
    </div>
  )
}

function BarSegment({
  segment: s,
  onClick,
}: {
  segment: Segment
  onClick: () => void
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          // The table below is the way in from the keyboard.
          tabIndex={-1}
          aria-label={[s.label, s.role?.name, s.note, s.description]
            .filter(Boolean)
            .join(", ")}
          data-path={s.path.join(" ")}
          onClick={onClick}
          className={cn(
            "absolute inset-y-0",
            s.inherits ? "data-dim:opacity-0" : "data-dim:opacity-25",
            s.fill === "used" &&
              "bg-[color-mix(in_oklab,var(--muted-foreground)_60%,var(--background))]"
          )}
          style={{
            left: `${s.left}%`,
            // A hairline of the track between neighbours.
            width: `calc(${s.width}% - 1px)`,
            minWidth: 3,
            backgroundColor:
              s.fill === "used" ? undefined : cssColor(s.fill ?? undefined),
          }}
        />
      </TooltipTrigger>
      <TooltipContent
        variant="panel"
        className="flex-col items-start gap-1 whitespace-nowrap"
      >
        <span className="flex items-center gap-2">
          <span className="font-mono">{s.label}</span>
          {s.role ? (
            <ColorBadge name={s.role.name} color={s.role.color || undefined} />
          ) : (
            <span className="text-muted-foreground">{s.note}</span>
          )}
        </span>
        {s.description && (
          <span className="max-w-72 truncate text-muted-foreground">
            {s.description}
          </span>
        )}
      </TooltipContent>
    </Tooltip>
  )
}

function ReservedPill({ row }: { row: SitePlanPrefixRow }) {
  return <Badge variant="secondary">{row.status?.name}</Badge>
}

function AddButton({
  onClick,
  children,
}: {
  onClick: () => void
  children: ReactNode
}) {
  return (
    <Button
      size="sm"
      variant="ghost"
      className="h-7 whitespace-nowrap"
      onClick={onClick}
    >
      <Plus className="h-3.5 w-3.5" /> {children}
    </Button>
  )
}

const INDENT = ["", "pl-5", "pl-10"]

function PlanTable({
  rows,
  indented,
  vlans,
  onAdd,
}: {
  rows: PlanRow[]
  /** The blocks are rows too, so what is inside them moves in. */
  indented: boolean
  vlans: boolean
  onAdd: OnAdd
}) {
  const columns: SimpleColumn<PlanRow>[] = [
    {
      id: "prefix",
      header: "Prefix",
      className: "min-w-64",
      cell: (r) => (
        <span
          className={cn(
            "inline-flex items-center gap-1.5 whitespace-nowrap",
            INDENT[r.depth - (indented ? 0 : 1)]
          )}
        >
          {r.kind === "gap" ? (
            <span className="font-mono text-[13px] text-muted-foreground">
              {r.label}
            </span>
          ) : (
            <Link
              to="/prefixes/$id"
              params={{ id: r.id }}
              className="link font-mono text-[13px]"
            >
              {r.cidr}
            </Link>
          )}
          {r.kind === "prefix" && r.reserved && <ReservedPill row={r} />}
          {r.kind === "prefix" && r.site && (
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
      className: "min-w-40",
      cell: (r) =>
        r.kind === "gap" ? (
          <span className="text-xs text-muted-foreground">Free</span>
        ) : (
          <RoleCell row={r} />
        ),
    },
    {
      id: "used",
      header: (
        <span className="inline-flex items-center gap-1">
          Used
          <InfoTip side="top">
            The share split into smaller prefixes, or the addresses in use where
            there are none.
          </InfoTip>
        </span>
      ),
      className: "min-w-40",
      cell: (r) =>
        r.kind === "gap" ? null : r.used_pct == null ? (
          dash
        ) : (
          <UtilCell
            pct={Math.round(r.used_pct)}
            plain={r.used_by === "prefixes"}
          />
        ),
    },
    {
      id: "free",
      header: "Largest free",
      className: "min-w-28",
      cell: (r) =>
        r.kind === "gap" ? null : r.largest_free ? (
          <span className="font-mono text-xs text-muted-foreground">
            {r.largest_free}
          </span>
        ) : (
          dash
        ),
    },
    ...(vlans
      ? [
          {
            id: "vlan",
            header: "VLAN",
            className: "min-w-32",
            cell: (r: PlanRow) =>
              r.kind === "gap" || !r.vlan ? null : (
                <Link
                  to="/vlans/$id"
                  params={{ id: r.vlan.id }}
                  className="link text-xs"
                >
                  {r.vlan.vlan_id} {r.vlan.name}
                </Link>
              ),
          },
        ]
      : []),
    {
      id: "description",
      header: "Description",
      flex: true,
      cell: (r) => (r.kind === "gap" ? null : <DescriptionCell row={r} />),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (r) =>
        r.kind === "gap"
          ? r.block.permissions.add_child && (
              <AddButton
                onClick={() => onAdd({ parent: r.block, gap: r.cidr })}
              >
                Add
              </AddButton>
            )
          : r.permissions.add_child && (
              <AddButton onClick={() => onAdd({ parent: r })}>
                Add child
              </AddButton>
            ),
    },
  ]
  return (
    <SimpleTable
      columns={columns}
      data={rows}
      getRowKey={(r) => r.key}
      rowProps={(r) => ({ "data-row": r.key })}
    />
  )
}

function usePatchPrefix() {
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
      refreshPrefixes(qc)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })
}

function RoleCell({
  row,
  placeholder = "-",
}: {
  row: SitePlanPrefixRow
  /** What stands where there is no role. */
  placeholder?: string
}) {
  const editable = row.permissions.change
  // The row's own site: a child here can belong to another one.
  const roles = usePrefixRoleOptions(row.site_id, editable)
  const patch = usePatchPrefix()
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
      placeholder={placeholder}
      aria-label={`Role of ${row.cidr}`}
      searchPlaceholder="Search roles…"
      emptyText="No prefix roles."
      disabled={patch.isPending}
      // Reads as the pill it holds; the control shows when pointed at.
      className="-ml-2.5 h-7 w-auto border-transparent bg-transparent text-xs shadow-none hover:border-input focus-visible:border-input dark:border-transparent dark:bg-transparent dark:hover:border-input [&>svg]:opacity-0 hover:[&>svg]:opacity-50 focus-visible:[&>svg]:opacity-50"
    />
  )
}

function DescriptionCell({ row }: { row: SitePlanPrefixRow }) {
  const [draft, setDraft] = useState<string | null>(null)
  const patch = usePatchPrefix()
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

function AddChildDialog({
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
  // What goes in a prefix is mostly for the same thing.
  const [roleId, setRoleId] = useState<string | null>(parent.role?.id ?? null)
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
      refreshPrefixes(qc)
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
            required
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
