import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Eye, EyeOff, Plus, RotateCcw } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  AccessoryType,
  Device,
  RackPathwayKind,
  RackPathwayLid,
  RackPathwayWayOut,
  RackPathwayRow,
  ResolvedPathway,
  ResolvedPathways,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import {
  KIND_LABEL,
  SUBKINDS,
  SUBKIND_LABEL,
  LID_LABEL,
  WAY_OUT_LABEL,
  changedPayload,
  formOf,
  fullPayload,
  isOwn,
  managerOccupants,
  resetPayload,
} from "@/lib/rack-pathways"
import type { PathwayForm } from "@/lib/rack-pathways"
import { Button } from "@/components/ui/button"
import { IconTip } from "@/components/icon-tip"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  FormCombobox,
  FormFooter,
  FormRow,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { DataTable } from "@/components/data-table"
import { buildRackPathwayColumns } from "@/components/columns/rack-pathway-columns"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { RackPartPreview, rackPartOption } from "@/components/rack-part"
import { RackPlacement } from "@/components/rack-placement"
import { cn } from "@/lib/utils"

export type Owner =
  | { rackId: string; rackTypeId?: never }
  | { rackTypeId: string; rackId?: never }

const ENDPOINT = "/api/rack-pathways/"

function send(id: string | null, body: Record<string, unknown>) {
  return api<RackPathwayRow>(id ? `${ENDPOINT}${id}/` : ENDPOINT, {
    method: id ? "PATCH" : "POST",
    body: JSON.stringify(body),
  })
}

function ownerBody(o: Owner): Record<string, string> {
  return o.rackId ? { rack_id: o.rackId } : { rack_type_id: o.rackTypeId ?? "" }
}

function ownerParams(o: Owner): string {
  return o.rackId ? `rack=${o.rackId}` : `rack_type=${o.rackTypeId}`
}

export function pathwaysKey(o: Owner) {
  return ["rack-pathways", o.rackId ?? o.rackTypeId]
}

const pathwaysQuery = (o: Owner) => ({
  queryKey: pathwaysKey(o),
  queryFn: () =>
    api<ResolvedPathways>(`${ENDPOINT}resolved/?${ownerParams(o)}`),
})

/** A level's pathways, merged. */
export const usePathways = (o: Owner) => useQuery(pathwaysQuery(o))

/** How many pathways the tab lists, hidden ones too. */
export function usePathwayCount(o: Owner) {
  const { canDo } = useMe()
  const enabled = canDo("rackpathway", "view")
  const q = useQuery({ ...pathwaysQuery(o), enabled })
  return enabled ? q.data?.items.length : undefined
}

/** Who may do what to a level's pathways - the table's rules, which the
 * elevation's layer follows too (the server still checks). */
export function usePathwayRights(level: "rack" | "type") {
  const { canDo } = useMe()
  const typeOk = level === "rack" || canDo("racktype", "change")
  const canAdd = canDo("rackpathway", "add") && typeOk
  const canChange = canDo("rackpathway", "change") && typeOk
  const canDelete = canDo("rackpathway", "delete") && typeOk
  return useMemo(
    () => ({
      canAdd,
      canChange,
      canDelete,
      /** Edit it: a row of its own, or an inherited one through its overlay
       * (made when there is none, so that needs add). */
      canEdit: (p: ResolvedPathway) =>
        canChange && !p.orphan && (isOwn(p, level) || canAdd || !!p.id),
      canRemove: (p: ResolvedPathway) =>
        canDelete && !!p.id && (isOwn(p, level) || p.orphan),
      /** Hide, show or reset an inherited one. */
      canOverlay: (p: ResolvedPathway) =>
        !isOwn(p, level) && !p.orphan && canChange && (canAdd || !!p.id),
    }),
    [level, canAdd, canChange, canDelete]
  )
}

/** A level's writes: `overlay` changes a pathway - an inherited one's row
 * patched when there is one, else made - and `remove` deletes a row. */
export function usePathwayWrites(owner: Owner) {
  const qc = useQueryClient()
  const key = pathwaysKey(owner)
  const invalidate = () => qc.invalidateQueries({ queryKey: key })
  const overlay = useMutation({
    mutationFn: ({
      p,
      body,
    }: {
      p: ResolvedPathway
      body: Record<string, unknown>
    }) =>
      p.id
        ? send(p.id, body)
        : send(null, { ...ownerBody(owner), key: p.key, ...body }),
    onSuccess: invalidate,
    onError: (err) => apiErrorToast(err),
  })
  const remove = useMutation({
    mutationFn: (id: string) =>
      api<void>(`${ENDPOINT}${id}/`, { method: "DELETE" }),
    onSuccess: invalidate,
    onError: (err) => apiErrorToast(err),
  })
  return { overlay, remove, invalidate }
}

/** A rack's or rack type's pathways (docs/dcim/racks.md → Pathways): what
 * it inherits from its kit, frame and type, and its own. */
export function RackPathwaysPane(owner: Owner) {
  const level = owner.rackId ? "rack" : "type"
  const rights = usePathwayRights(level)
  const { canAdd } = rights
  const [editing, setEditing] = useState<ResolvedPathway | null>(null)
  const [adding, setAdding] = useState(false)

  const q = useQuery(pathwaysQuery(owner))
  const { overlay, remove, invalidate } = usePathwayWrites(owner)

  const columns = useMemo(
    () =>
      buildRackPathwayColumns({
        rackId: owner.rackId,
        include:
          level === "rack"
            ? [
                "name",
                "source",
                "kind",
                "subkind",
                "where",
                "units",
                "size",
                "full",
                "fill",
                "devices",
                "cables",
                "model",
              ]
            : [
                "name",
                "source",
                "kind",
                "subkind",
                "where",
                "units",
                "size",
                "fill",
                "model",
              ],
        actions: {
          onEdit: (p) => setEditing(p),
          canEdit: rights.canEdit,
          onDelete: (p) => p.id && remove.mutate(p.id),
          canDelete: rights.canRemove,
          extra: (p) => {
            if (!rights.canOverlay(p)) return null
            return (
              <>
                {p.id && p.overridden.length > 0 && (
                  <IconTip label="Reset">
                    <Button
                      size="icon"
                      variant="ghost"
                      className="h-7 w-7 text-muted-foreground hover:text-foreground"
                      onClick={() =>
                        overlay.mutate({ p, body: resetPayload() })
                      }
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                    </Button>
                  </IconTip>
                )}
                <IconTip label={p.hidden ? "Show" : "Hide"}>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                    onClick={() =>
                      overlay.mutate({ p, body: { hidden: !p.hidden } })
                    }
                  >
                    {p.hidden ? (
                      <Eye className="h-3.5 w-3.5" />
                    ) : (
                      <EyeOff className="h-3.5 w-3.5" />
                    )}
                  </Button>
                </IconTip>
              </>
            )
          },
        },
      }),
    [level, rights, overlay, remove]
  )

  if (q.isLoading) return <Loading />
  if (q.isError) return <QueryError error={q.error} />
  const doc = q.data
  if (!doc) return null

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          {doc.kit ? `Kit ${doc.kit.name}` : "No kit"} · U{doc.units[0]}-U
          {doc.units[1]}
        </p>
        {canAdd && (
          <Button size="sm" onClick={() => setAdding(true)}>
            <Plus className="h-3.5 w-3.5" /> Add
          </Button>
        )}
      </div>
      {doc.items.length === 0 ? (
        <EmptyState title="No pathways" />
      ) : (
        <DataTable
          data={doc.items}
          columns={columns}
          tableId={level === "rack" ? "rack-pathways" : "rack-type-pathways"}
          searchable={false}
          unpaged
          rowClassName={(p) => (p.hidden ? "text-muted-foreground" : undefined)}
        />
      )}
      <PathwayDialog
        owner={owner}
        level={level}
        pathway={editing}
        defaultFill={doc.fill_limit_pct}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
        onSaved={invalidate}
      />
    </section>
  )
}

const KINDS: RackPathwayKind[] = ["vertical", "horizontal", "entry", "channel"]

const MANAGER_KINDS: RackPathwayKind[] = ["horizontal", "vertical"]

const WAY_OUTS = Object.keys(WAY_OUT_LABEL) as RackPathwayWayOut[]
const LIDS = Object.keys(LID_LABEL) as RackPathwayLid[]

/** Adds a horizontal manager in the unit picked on the rack's elevation;
 * open while there is one. */
export function AddManagerDialog({
  rackId,
  face,
  unit,
  defaultFill,
  onClose,
}: {
  rackId: string
  face: "front" | "rear"
  unit: number | null
  defaultFill: number
  onClose: () => void
}) {
  const qc = useQueryClient()
  const preset = useMemo(
    () => ({
      kind: "horizontal" as const,
      face,
      u_from: String(unit ?? ""),
      u_to: String(unit ?? ""),
    }),
    [face, unit]
  )
  return (
    <PathwayDialog
      owner={{ rackId }}
      level="rack"
      pathway={null}
      preset={preset}
      defaultFill={defaultFill}
      open={unit != null}
      onOpenChange={(o) => !o && onClose()}
      onSaved={() => {
        qc.invalidateQueries({ queryKey: pathwaysKey({ rackId }) })
        qc.invalidateQueries({ queryKey: ["rack-scene", rackId] })
      }}
    />
  )
}

export function PathwayDialog({
  owner,
  level,
  pathway,
  preset,
  defaultFill,
  open,
  onOpenChange,
  onSaved,
}: {
  owner: Owner
  level: "rack" | "type"
  pathway: ResolvedPathway | null
  preset?: Partial<PathwayForm>
  defaultFill: number
  open: boolean
  onOpenChange: (open: boolean) => void
  onSaved: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            {pathway ? `Edit ${pathway.label}` : "Add pathway"}
          </DialogTitle>
        </DialogHeader>
        {open && (
          <PathwayEditor
            owner={owner}
            level={level}
            pathway={pathway}
            preset={preset}
            defaultFill={defaultFill}
            onCancel={() => onOpenChange(false)}
            onSaved={() => {
              onSaved()
              onOpenChange(false)
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

/** The pathway form - the Pathways tab's dialog and the elevation's panel:
 * a new pathway (with `preset`'s fields filled in), one of this level's own
 * (every field sent) or an inherited one (only what changed, on its
 * overlay row). `compact` lays it out for a narrow panel. */
export function PathwayEditor({
  owner,
  level,
  pathway,
  preset,
  defaultFill,
  compact = false,
  managersOnly = false,
  onCancel,
  onSaved,
}: {
  owner: Owner
  level: "rack" | "type"
  pathway: ResolvedPathway | null
  preset?: Partial<PathwayForm>
  defaultFill: number
  compact?: boolean
  /** Adds a cable manager: no entries and no 0U channels to pick. */
  managersOnly?: boolean
  onCancel: () => void
  onSaved: (row: RackPathwayRow) => void
}) {
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const own = pathway ? isOwn(pathway, level) : true
  // Filled in from the start (a select must never see a blank first), and
  // again when what it edits changes on the server (a save, a drag on the
  // elevation) - not on a refetch that brings the same values.
  const startForm = useMemo(() => {
    const f = { ...formOf(pathway, defaultFill), ...(pathway ? {} : preset) }
    if (!pathway && !f.kind) f.kind = "vertical"
    return f
  }, [pathway, preset, defaultFill])
  const [form, setForm] = useState<PathwayForm>(startForm)
  const [initial, setInitial] = useState<PathwayForm>(startForm)
  const [accessory, setAccessory] = useState<string | null>(
    pathway?.accessory_type?.id ?? null
  )
  const [device, setDevice] = useState<string | null>(
    pathway?.device?.id ?? null
  )
  const startKey = JSON.stringify([
    pathway?.key ?? null,
    pathway?.id ?? null,
    startForm,
    pathway?.accessory_type?.id ?? null,
    pathway?.device?.id ?? null,
  ])
  useEffect(() => {
    setForm(startForm)
    setInitial(startForm)
    setAccessory(pathway?.accessory_type?.id ?? null)
    setDevice(pathway?.device?.id ?? null)
    reset()
    // startKey stands for startForm and the pathway's references.
  }, [startKey, reset])

  const set = (k: keyof PathwayForm) => (v: string | null) => {
    // The server's word on the units is about the ones it was sent.
    if (k === "u_from" || k === "u_to") reset()
    setForm((f) => ({ ...f, [k]: v ?? "" }))
  }
  const kind = (form.kind || "vertical") as RackPathwayKind

  const managers = useQuery({
    queryKey: ["accessory-types", "cable-manager"],
    queryFn: () =>
      apiAll<AccessoryType>("/api/accessory-types/?kind=cable-manager"),
    enabled: kind === "vertical" || kind === "horizontal",
    staleTime: 5 * 60_000,
  })
  const managerOptions = (managers.data?.results ?? [])
    .filter((a) => (kind === "vertical" ? !a.u_height : !!a.u_height))
    .map(rackPartOption)
  const devices = useQuery({
    queryKey: ["devices", { rack: owner.rackId, picker: "pathway" }],
    queryFn: () => apiAll<Device>(`/api/devices/?rack=${owner.rackId}`),
    enabled: !!owner.rackId && kind === "horizontal",
  })
  const deviceOptions = (devices.data?.results ?? [])
    .filter((d) => d.position != null)
    .map((d) => ({ value: d.id, label: `${d.name} · U${d.position}` }))

  // The rack beside the form, to pick a horizontal manager's units on. The
  // panel on the elevation has the rack itself next to it.
  const rackId = !compact && kind === "horizontal" ? owner.rackId : undefined
  const pathways = useQuery({
    ...pathwaysQuery(owner),
    enabled: !!rackId,
  })
  const taken = useMemo(
    () =>
      devices.data &&
      pathways.data && [
        ...devices.data.results,
        ...managerOccupants(pathways.data.items, pathway?.key),
      ],
    [devices.data, pathways.data, pathway?.key]
  )
  const from = Number(form.u_from) || 0
  const model = managers.data?.results.find((a) => a.id === accessory)
  const modelHeight = model?.u_height
  const through =
    form.subkind === "brush" ||
    !!model?.pathway?.passes?.some((p) => p.kind === "brush")
  const hasLid =
    kind === "horizontal"
      ? !!model?.pathway?.has_lid
      : kind === "vertical" && !!pathway?.has_lid
  // As tall as its units say, before it has any as its model.
  const height = from
    ? Math.max(1, (Number(form.u_to) || from) - from + 1)
    : modelHeight || 1
  const place = (lo: number, h: number) => {
    reset()
    setForm((f) => ({ ...f, u_from: String(lo), u_to: String(lo + h - 1) }))
  }
  const pickModel = (id: string | null) => {
    setAccessory(id)
    const picked = managers.data?.results.find((a) => a.id === id)
    const h = picked?.u_height
    const type = SUBKINDS[kind].find((s) => s === picked?.pathway?.kind)
    if (type) set("subkind")(type)
    if (kind === "horizontal" && h && from) place(from, h)
  }

  const mutation = useMutation({
    mutationFn: () => {
      const refs = {
        accessory_type_id: accessory,
        ...(owner.rackId
          ? { device_id: kind === "horizontal" ? device : null }
          : {}),
      }
      if (pathway && !own) {
        const body: Record<string, unknown> = changedPayload(initial, form)
        if (accessory !== (pathway.accessory_type?.id ?? null))
          body.accessory_type_id = accessory
        if (owner.rackId && device !== (pathway.device?.id ?? null))
          body.device_id = device
        return pathway.id
          ? send(pathway.id, body)
          : send(null, { ...ownerBody(owner), key: pathway.key, ...body })
      }
      const body = { ...fullPayload(form), ...refs }
      return pathway?.id
        ? send(pathway.id, body)
        : send(null, { ...ownerBody(owner), ...body })
    },
    onSuccess: (row) => {
      toast.success(
        pathway
          ? "Pathway saved"
          : managersOnly
            ? "Cable manager added"
            : "Pathway added"
      )
      onSaved(row)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const sided =
    kind === "vertical" || kind === "channel" || form.surface === "side"
  const faces =
    kind === "channel"
      ? [
          { value: "front", label: "Front" },
          { value: "rear", label: "Rear" },
        ]
      : [
          { value: "front", label: "Front" },
          { value: "rear", label: "Rear" },
          { value: "full", label: "Full depth" },
        ]

  const fields = (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        mutation.mutate()
      }}
      className={cn("grid gap-4", rackId && "content-start lg:w-[29rem]")}
    >
      <FormRow>
        <FormSelect
          label="Kind"
          value={kind}
          disabled={!!pathway}
          onChange={(v) =>
            v && setForm((f) => ({ ...f, kind: v, subkind: "", way_out: "" }))
          }
          options={(managersOnly ? MANAGER_KINDS : KINDS).map((k) => ({
            value: k,
            label: KIND_LABEL[k],
          }))}
          error={fieldErrors.kind}
        />
        <FormText
          label="Name"
          value={form.name}
          onChange={set("name")}
          placeholder={pathway?.label}
          error={fieldErrors.name}
        />
      </FormRow>
      {(kind === "vertical" || kind === "horizontal") && (
        <FormCombobox
          label="Model"
          value={accessory}
          onChange={pickModel}
          noneLabel="None"
          placeholder="No model"
          searchPlaceholder="Search cable managers…"
          emptyText="No cable managers"
          options={managerOptions}
          error={fieldErrors.accessory_type_id}
        />
      )}
      {!compact && model?.model_url && <RackPartPreview part={model} />}
      <FormRow>
        {SUBKINDS[kind].length > 0 && (
          <FormSelect
            label="Type"
            value={form.subkind || null}
            onChange={set("subkind")}
            noneLabel="None"
            options={SUBKINDS[kind].map((s) => ({
              value: s,
              label: SUBKIND_LABEL[s],
            }))}
            error={fieldErrors.subkind}
          />
        )}
        {kind === "entry" && (
          <FormSelect
            label="Surface"
            value={form.surface || null}
            onChange={set("surface")}
            options={[
              { value: "top", label: "Roof" },
              { value: "bottom", label: "Floor" },
              { value: "side", label: "Side panel" },
            ]}
            error={fieldErrors.surface}
          />
        )}
      </FormRow>
      <FormRow>
        {sided && (
          <FormSelect
            label="Side"
            value={form.side || null}
            onChange={set("side")}
            options={[
              { value: "left", label: "Left" },
              { value: "right", label: "Right" },
            ]}
            error={fieldErrors.side}
          />
        )}
        {kind !== "entry" && (
          <FormSelect
            label="Face"
            value={form.face || null}
            onChange={set("face")}
            options={faces}
            error={fieldErrors.face}
          />
        )}
      </FormRow>
      {kind !== "entry" && (
        <FormRow>
          <FormText
            label="From"
            hint="U"
            type="number"
            min={1}
            value={form.u_from}
            onChange={set("u_from")}
            error={fieldErrors.u_from}
          />
          <FormText
            label="To"
            hint="U"
            type="number"
            min={1}
            value={form.u_to}
            onChange={set("u_to")}
            error={fieldErrors.u_to}
          />
        </FormRow>
      )}
      {kind === "channel" ? (
        <FormRow>
          <FormText
            label="Offset"
            hint="mm"
            type="number"
            min={0}
            value={form.offset_mm}
            onChange={set("offset_mm")}
            error={fieldErrors.offset_mm}
          />
          <FormText
            label="Depth"
            hint="mm"
            type="number"
            min={0}
            value={form.depth_mm}
            onChange={set("depth_mm")}
            error={fieldErrors.depth_mm}
          />
        </FormRow>
      ) : (
        <FormRow cols={compact ? 2 : 3}>
          <FormText
            label="Width"
            hint="mm"
            type="number"
            min={1}
            value={form.inner_w_mm}
            onChange={set("inner_w_mm")}
            error={fieldErrors.inner_w_mm}
          />
          <FormText
            label={kind === "entry" ? "Height" : "Depth"}
            hint="mm"
            type="number"
            min={1}
            value={form.inner_d_mm}
            onChange={set("inner_d_mm")}
            error={fieldErrors.inner_d_mm}
          />
          <FormText
            label="Fill limit"
            hint="%"
            type="number"
            min={1}
            max={100}
            placeholder={String(defaultFill)}
            value={form.fill_limit_pct}
            onChange={set("fill_limit_pct")}
            error={fieldErrors.fill_limit_pct}
          />
        </FormRow>
      )}
      {kind === "entry" && (
        <FormRow>
          <FormText
            label="Across"
            hint="mm"
            type="number"
            value={form.x_mm}
            onChange={set("x_mm")}
            error={fieldErrors.x_mm}
          />
          <FormText
            label="Back"
            hint="mm"
            type="number"
            min={0}
            value={form.y_mm}
            onChange={set("y_mm")}
            error={fieldErrors.y_mm}
          />
        </FormRow>
      )}
      {kind === "horizontal" && (
        <FormSelect
          label="Cables leave"
          info="Auto takes the side each port is nearest to. Only a brush lets cables through to the rear."
          value={form.way_out || "auto"}
          // Auto over nothing set is no change.
          onChange={(v) =>
            set("way_out")(v === "auto" && !initial.way_out ? "" : v)
          }
          options={WAY_OUTS.map((w) => ({
            value: w,
            label: WAY_OUT_LABEL[w],
            disabled: w === "rear" && !through,
          }))}
          error={fieldErrors.way_out}
        />
      )}
      {hasLid && (
        <FormSelect
          label="Lid"
          info="Auto takes the lid off while the 3D view shows cables."
          value={form.lid || "auto"}
          onChange={(v) => set("lid")(v === "auto" && !initial.lid ? "" : v)}
          options={LIDS.map((l) => ({ value: l, label: LID_LABEL[l] }))}
          error={fieldErrors.lid}
        />
      )}
      {kind === "horizontal" && owner.rackId && (
        <FormCombobox
          label="Device"
          value={device}
          onChange={setDevice}
          noneLabel="None"
          placeholder="No device"
          searchPlaceholder="Search devices…"
          emptyText="No devices in units"
          options={deviceOptions}
          error={fieldErrors.device_id}
        />
      )}
      <FormTextarea
        label="Description"
        value={form.description}
        onChange={(v) => set("description")(v)}
        rows={2}
        error={fieldErrors.description}
      />
      {(fieldErrors.key || fieldErrors.rack_id) && (
        <p className="text-sm text-destructive">
          {fieldErrors.key || fieldErrors.rack_id}
        </p>
      )}
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={
          pathway
            ? "Save changes"
            : managersOnly
              ? "Add cable manager"
              : "Add pathway"
        }
        // The buttons stay in sight while the panel or the dialog scrolls.
        className={
          compact
            ? "sticky -bottom-3 -mx-3 mt-0 border-t border-border bg-background px-3 py-2"
            : "sticky -bottom-6 z-10 -mx-6 mt-0 bg-popover px-6 py-3"
        }
      />
    </form>
  )
  if (!rackId) return fields
  return (
    <div className="grid gap-6 lg:grid-cols-[29rem_32rem]">
      {fields}
      <RackPlacement
        rackId={rackId}
        devices={taken}
        deviceId={device ?? undefined}
        name={
          form.name ||
          managerOptions.find((o) => o.value === accessory)?.label ||
          pathway?.label ||
          "Cable manager"
        }
        position={form.u_from}
        face={form.face === "front" || form.face === "rear" ? form.face : ""}
        mount={{
          width: "full",
          side: "",
          fullDepth: form.face === "full",
          height,
        }}
        className="max-h-[36rem]"
        onPlace={(lo, face) => {
          place(lo, height)
          if (form.face !== "full") set("face")(face)
        }}
      />
    </div>
  )
}
