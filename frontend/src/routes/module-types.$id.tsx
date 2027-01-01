import { AssignToSiteButton, useCatalogScope } from "@/components/local-catalog"
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router"
import { CustomFieldValues } from "@/components/custom-field-display"
import { useUrlTab } from "@/lib/use-url-tab"
import { plainDescription } from "@/lib/description-links"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Pencil, Plus, Trash2 } from "lucide-react"
import { useCallback, useEffect, useMemo, useState } from "react"
import type { ColumnDef } from "@tanstack/react-table"
import { toast } from "sonner"

import {
  api,
  type ModuleInterfaceTemplate,
  type ModulePowerPortTemplate,
  type ModuleType,
} from "@/lib/api"
import { upsSummary } from "@/lib/ups"
import { apiAll } from "@/lib/api-all"
import { Button } from "@/components/ui/button"
import { IconTip } from "@/components/icon-tip"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { ScrollFrame } from "@/components/table-scroll"
import { DataTable } from "@/components/data-table"
import {
  ComponentTemplateDialog,
  templateOwner,
} from "@/components/component-template-dialog"
import type {
  AnyTemplate,
  ModuleTemplateKind,
} from "@/components/component-template-dialog"
import { EXTRA_COLUMNS } from "@/components/device-type-components-pane"
import {
  FormCheckbox,
  FormCombobox,
  FormFooter,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { KvCard, dash, mono, type KvRow } from "@/components/kv-card"
import { Model3DCard } from "@/components/model-3d-card"
import { ModelViewerCard } from "@/components/model-viewer-card"
import { createEach, expandNameRange } from "@/lib/name-range"
import { EditButton, DeleteButton } from "@/components/action-ribbon"
import { DetailHero, DetailShell, DetailTab } from "@/components/detail-shell"
import { ChangeLogPanel } from "@/components/audit/change-log-panel"
import { JournalPanel } from "@/components/audit/journal-panel"
import { ObjectDocuments } from "@/components/object-documents"
import { DeviceTypeFaceplatePane } from "@/components/device-type-faceplate-pane"
import { QueryError } from "@/components/query-error"
import { ModuleTypeDeleteDialog } from "@/routes/module-types.index"
import { CoolingMethodText } from "@/components/cells/cooling-cell"
import { Loading } from "@/components/loading"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import { objCan, useMe } from "@/lib/use-me"
import {
  LocalityBadge,
  PromoteToGlobalButton,
} from "@/components/locality-badge"
import {
  CopyChangesCard,
  CopyOfBadge,
  CopyToSiteButton,
  LocalCopiesSection,
  MoveMembersButton,
} from "@/components/type-copies"
import { apiErrorToast } from "@/lib/api-toast"
import { useRowVersion } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"

export const Route = createFileRoute("/module-types/$id")({
  component: ModuleTypeDetail,
})

function ModuleTypeDetail() {
  const { id } = Route.useParams()
  const q = useQuery({
    queryKey: ["module-type", id],
    queryFn: () => api<ModuleType>(`/api/module-types/${id}/`),
  })
  if (q.isLoading) return <Loading />
  if (q.isError)
    return (
      <div className="p-6">
        <QueryError error={q.error} />
      </div>
    )
  if (!q.data) return null
  return <Body moduleType={q.data} />
}

function Body({ moduleType: m }: { moduleType: ModuleType }) {
  const [tab, setTab] = useUrlTab<
    "overview" | "faceplate" | "documents" | "journal" | "history"
  >("overview")
  const { canDo, editableSites } = useMe()
  const nav = useNavigate()
  const [deleting, setDeleting] = useState<ModuleType | null>(null)
  // A global or another site's module type is read-only to a site-limited
  // editor under site separation (#559); the row's flags say so.
  const canChange = objCan(m, "change", canDo("moduletype", "change"))
  const canRemove = objCan(m, "delete", canDo("moduletype", "delete"))
  const { canAssign } = useCatalogScope(m, "moduletype")
  const canPromote =
    !!m.owning_site && editableSites === "all" && canDo("moduletype", "change")
  const goBack = useCallback(() => nav({ to: "/module-types" }), [nav])

  const rows: KvRow[] = [
    {
      label: "Manufacturer",
      value: m.manufacturer ? (
        <Link
          to="/manufacturers/$id"
          params={{ id: m.manufacturer.id }}
          className="link"
        >
          {m.manufacturer.name}
        </Link>
      ) : (
        dash
      ),
    },
    { label: "Part number", value: mono(m.part_number) },
    {
      label: "Bays it fills",
      value: <span className="num">{m.bay_width ?? 1}</span>,
    },
    ...(m.ups ? [{ label: "UPS", value: upsSummary(m.ups) }] : []),
    { label: "Cooling", value: <CoolingMethodText value={m.cooling_method} /> },
    {
      label: "Installed",
      value: <span className="num">{m.module_count}</span>,
    },
  ]

  return (
    <DetailShell
      backTo="/module-types"
      backLabel="Module types"
      title={m.name}
      edit={
        canChange && (
          <EditButton to="/module-types/$id/edit" params={{ id: m.id }} />
        )
      }
      remove={canRemove && <DeleteButton onClick={() => setDeleting(m)} />}
      actions={
        <>
          {!m.owning_site && !m.copied_from && canDo("moduletype", "add") && (
            <CopyToSiteButton kind="module-types" type={m} />
          )}
          {canDo("module", "change") && (
            <MoveMembersButton
              kind="module-types"
              type={m}
              origin={m.copied_from ?? null}
            />
          )}
        </>
      }
      hero={
        <DetailHero
          title={m.name}
          badges={
            <>
              <LocalityBadge owningSite={m.owning_site} />
              {m.copied_from && (
                <CopyOfBadge kind="module-types" origin={m.copied_from} />
              )}
              {canPromote && (
                <PromoteToGlobalButton
                  url={`/api/module-types/${m.id}/promote/`}
                  name={m.name}
                  invalidate={[["module-types"], ["module-type", m.id]]}
                />
              )}
              {canAssign && (
                <AssignToSiteButton
                  endpoint="/api/module-types/"
                  entry={m}
                  invalidate={[["module-types"], ["module-type", m.id]]}
                  copy={{ detailTo: "/module-types/$id" }}
                />
              )}
            </>
          }
          description={plainDescription(m.description)}
        />
      }
      tabs={[
        {
          value: "overview",
          label: "Overview",
          count: m.interface_template_count,
        },
        { value: "faceplate", label: "Faceplate" },
        { value: "documents", label: "Documents", count: m.document_count },
        { value: "journal", label: "Journal" },
        { value: "history", label: "Change log" },
      ]}
      tab={tab}
      onTabChange={(v) => setTab(v as typeof tab)}
    >
      <DetailTab value="overview">
        {m.copied_from && (
          <div className="mb-6">
            <CopyChangesCard
              kind="module-types"
              type={{ ...m, copied_from: m.copied_from }}
              memberCount={m.module_count}
            />
          </div>
        )}
        <div className="grid gap-6 lg:grid-cols-2">
          <KvCard title="Module type" rows={rows} />
          {!m.copied_from && !m.owning_site && (
            <LocalCopiesSection kind="module-types" type={m} />
          )}
          <CustomFieldValues
            model="moduletype"
            values={m.custom_fields}
            layout="cards"
          />
          {m.model_3d && (
            <ModelViewerCard
              source={{
                model: {
                  url: m.model_3d,
                  fit: "native",
                  up: m.model_3d_up ?? "y",
                  front: m.model_3d_front ?? "+z",
                },
              }}
            />
          )}
          {!m.model_3d && m.model_3d_generated && (
            <ModelViewerCard
              sourceLabel="Generated"
              source={{
                model: {
                  url: m.model_3d_generated.url,
                  fit: "native",
                  up: "y",
                  front: "-z",
                },
              }}
            />
          )}
          <Model3DCard
            kind="module-types"
            id={m.id}
            own={m.model_3d ?? null}
            farUrl={m.model_3d_far ?? null}
            scan={m.model_3d_scan ?? null}
            fit={m.model_3d_fit ?? "auto"}
            up={m.model_3d_up ?? "y"}
            front={m.model_3d_front ?? "+z"}
            canEdit={canChange}
            queryKey={["module-type", m.id]}
            generated={m.model_3d_generated ?? null}
          />
        </div>
        <div className="mt-6">
          <InterfaceTemplatesPane moduleTypeId={m.id} canWrite={canChange} />
        </div>
        <div className="mt-6">
          <PowerPortTemplatesPane moduleTypeId={m.id} canWrite={canChange} />
        </div>
        <div className="mt-6">
          <PanelPortTemplatesPane
            moduleTypeId={m.id}
            kind="rear-port"
            canWrite={canChange}
          />
        </div>
        <div className="mt-6">
          <PanelPortTemplatesPane
            moduleTypeId={m.id}
            kind="front-port"
            canWrite={canChange}
          />
        </div>
      </DetailTab>
      <DetailTab value="faceplate">
        {/* Modules are 1U full-width blades to the builder; the layout is
            composed into the host device's render at its bay. */}
        <DeviceTypeFaceplatePane
          deviceType={{
            id: m.id,
            faceplate: m.faceplate,
            u_height: 1,
            rack_width: "full",
          }}
          moduleMode
        />
      </DetailTab>
      <DetailTab value="documents">
        <ObjectDocuments objectType="api.moduletype" objectId={m.id} />
      </DetailTab>
      <DetailTab value="journal">
        <JournalPanel objectType="api.moduletype" objectId={m.id} />
      </DetailTab>
      <DetailTab value="history">
        <ChangeLogPanel objectType="api.moduletype" objectId={m.id} />
      </DetailTab>

      <ModuleTypeDeleteDialog
        moduleType={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        onDeleted={goBack}
      />
    </DetailShell>
  )
}

/** The interfaces this module contributes when installed. Names may carry
 * {module} (→ bay position) and {position} (→ stack member). */
function InterfaceTemplatesPane({
  moduleTypeId,
  canWrite,
}: {
  moduleTypeId: string
  canWrite: boolean
}) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState<ModuleInterfaceTemplate | null>(null)
  const [adding, setAdding] = useState(false)

  const q = useQuery({
    queryKey: ["mt-interface-templates", moduleTypeId],
    queryFn: () =>
      apiAll<ModuleInterfaceTemplate>(
        `/api/module-interface-templates/?module_type=${moduleTypeId}`
      ),
  })
  const del = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/module-interface-templates/${id}/`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["mt-interface-templates", moduleTypeId],
      })
      qc.invalidateQueries({ queryKey: ["module-type", moduleTypeId] })
    },
    onError: (err) => apiErrorToast(err),
  })
  const rows = q.data?.results ?? []

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
          Interface templates
        </h3>
        {canWrite && (
          <Button size="sm" onClick={() => setAdding(true)}>
            <Plus className="h-3.5 w-3.5" /> Add
          </Button>
        )}
      </div>
      {q.isError ? (
        <QueryError error={q.error} />
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No interface templates. Use{" "}
          <code className="font-mono">{"{module}"}</code> in names - it resolves
          to the bay's position when the module is installed - and{" "}
          <code className="font-mono">[1-24]</code> for one template per port.
        </p>
      ) : (
        <ScrollFrame className="rounded-lg border border-border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Enabled</TableHead>
                <TableHead>Mgmt only</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((t) => (
                <TableRow key={t.id}>
                  <TableCell className="font-mono font-medium">
                    {t.name}
                  </TableCell>
                  <TableCell className="font-mono text-xs">
                    {t.type || "-"}
                  </TableCell>
                  <TableCell className="text-xs">
                    {t.enabled ? "Yes" : "No"}
                  </TableCell>
                  <TableCell className="text-xs">
                    {t.mgmt_only ? "Yes" : "-"}
                  </TableCell>
                  <TableCell>
                    {canWrite && (
                      <div className="flex justify-end gap-1">
                        <IconTip label="Edit">
                          <Button
                            size="icon"
                            variant="ghost"
                            className="h-7 w-7"
                            onClick={() => setEditing(t)}
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                        </IconTip>
                        <IconTip label="Delete">
                          <Button
                            size="icon"
                            variant="ghost"
                            className="h-7 w-7 text-destructive hover:text-destructive"
                            onClick={() => del.mutate(t.id)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </IconTip>
                      </div>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </ScrollFrame>
      )}

      <ModuleInterfaceTemplateDialog
        moduleTypeId={moduleTypeId}
        template={editing}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
      />
    </section>
  )
}

/** The power inlets this module contributes when installed - a PSU's, so
 * the host device's power can be cabled through it. */
function PowerPortTemplatesPane({
  moduleTypeId,
  canWrite,
}: {
  moduleTypeId: string
  canWrite: boolean
}) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState<ModulePowerPortTemplate | null>(null)
  const [adding, setAdding] = useState(false)

  const q = useQuery({
    queryKey: ["mt-power-port-templates", moduleTypeId],
    queryFn: () =>
      apiAll<ModulePowerPortTemplate>(
        `/api/module-power-port-templates/?module_type=${moduleTypeId}`
      ),
  })
  const del = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/module-power-port-templates/${id}/`, {
        method: "DELETE",
      }),
    onSuccess: () =>
      qc.invalidateQueries({
        queryKey: ["mt-power-port-templates", moduleTypeId],
      }),
    onError: (err) => apiErrorToast(err),
  })
  const rows = q.data?.results ?? []

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
          Power port templates
        </h3>
        {canWrite && (
          <Button size="sm" onClick={() => setAdding(true)}>
            <Plus className="h-3.5 w-3.5" /> Add
          </Button>
        )}
      </div>
      {q.isError ? (
        <QueryError error={q.error} />
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No power port templates.
        </p>
      ) : (
        <ScrollFrame className="rounded-lg border border-border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Maximum draw</TableHead>
                <TableHead>Allocated draw</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((t) => (
                <TableRow key={t.id}>
                  <TableCell className="font-mono font-medium">
                    {t.name}
                  </TableCell>
                  <TableCell className="font-mono text-xs">
                    {t.type || "-"}
                  </TableCell>
                  <TableCell className="num text-xs">
                    {t.maximum_draw != null ? `${t.maximum_draw} W` : "-"}
                  </TableCell>
                  <TableCell className="num text-xs">
                    {t.allocated_draw != null ? `${t.allocated_draw} W` : "-"}
                  </TableCell>
                  <TableCell>
                    {canWrite && (
                      <div className="flex justify-end gap-1">
                        <IconTip label="Edit">
                          <Button
                            size="icon"
                            variant="ghost"
                            className="h-7 w-7"
                            onClick={() => setEditing(t)}
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                        </IconTip>
                        <IconTip label="Delete">
                          <Button
                            size="icon"
                            variant="ghost"
                            className="h-7 w-7 text-destructive hover:text-destructive"
                            onClick={() => del.mutate(t.id)}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </IconTip>
                      </div>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </ScrollFrame>
      )}

      <ModulePowerPortTemplateDialog
        moduleTypeId={moduleTypeId}
        template={editing}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
      />
    </section>
  )
}

const PANEL_PORT_SECTION: Record<
  ModuleTemplateKind,
  { title: string; empty: string }
> = {
  "rear-port": {
    title: "Rear port templates",
    empty: "No rear port templates.",
  },
  "front-port": {
    title: "Front port templates",
    empty: "No front port templates. Each maps to a rear-port position.",
  },
}

/** A patch-panel insert's rear or front ports (#544) - stamped onto the
 * panel when the module is installed, each front port on the rear port its
 * own module stamped. Same columns and dialog as a device type's. */
function PanelPortTemplatesPane({
  moduleTypeId,
  kind,
  canWrite,
}: {
  moduleTypeId: string
  kind: ModuleTemplateKind
  canWrite: boolean
}) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState<AnyTemplate | null>(null)
  const [adding, setAdding] = useState(false)
  const owner = templateOwner(kind, moduleTypeId, true)
  const fronts = templateOwner("front-port", moduleTypeId, true)

  const q = useQuery({
    queryKey: owner.queryKey,
    queryFn: () => apiAll<AnyTemplate>(`${owner.endpoint}?${owner.filter}`),
  })
  const del = useMutation({
    mutationFn: (id: string) =>
      api<void>(`${owner.endpoint}${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: owner.queryKey })
      // A rear port takes its front ports with it.
      if (kind === "rear-port")
        qc.invalidateQueries({ queryKey: fronts.queryKey })
    },
    onError: (err) => apiErrorToast(err),
  })

  const columns = useMemo<ColumnDef<AnyTemplate>[]>(
    () => [
      {
        id: "name",
        header: "Name",
        cell: ({ row }) => (
          <span className="font-mono font-medium">{row.original.name}</span>
        ),
      },
      ...EXTRA_COLUMNS[kind],
      {
        id: "description",
        header: "Description",
        cell: ({ row }) =>
          row.original.description ? (
            <span className="text-xs text-muted-foreground">
              {row.original.description}
            </span>
          ) : (
            dash
          ),
      },
      {
        id: "actions",
        header: "",
        enableHiding: false,
        cell: ({ row }) =>
          canWrite ? (
            <div className="flex justify-end gap-1">
              <IconTip label="Edit">
                <Button
                  size="icon"
                  variant="ghost"
                  className="h-7 w-7"
                  onClick={() => setEditing(row.original)}
                >
                  <Pencil className="h-3.5 w-3.5" />
                </Button>
              </IconTip>
              <IconTip label="Delete">
                <Button
                  size="icon"
                  variant="ghost"
                  className="h-7 w-7 text-destructive hover:text-destructive"
                  onClick={() => del.mutate(row.original.id)}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </IconTip>
            </div>
          ) : null,
      },
    ],
    [kind, canWrite, del]
  )
  const rows = q.data?.results ?? []
  const section = PANEL_PORT_SECTION[kind]

  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
          {section.title}
        </h3>
        {canWrite && (
          <Button size="sm" onClick={() => setAdding(true)}>
            <Plus className="h-3.5 w-3.5" /> Add
          </Button>
        )}
      </div>
      {q.isError ? (
        <QueryError error={q.error} />
      ) : q.isLoading ? (
        <Loading />
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">{section.empty}</p>
      ) : (
        <DataTable
          data={rows}
          total={q.data?.count}
          columns={columns}
          flexColumn="description"
          embedded
        />
      )}

      <ComponentTemplateDialog
        kind={kind}
        deviceTypeId={moduleTypeId}
        moduleType
        template={editing}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
      />
    </section>
  )
}

function ModulePowerPortTemplateDialog({
  moduleTypeId,
  template,
  open,
  onOpenChange,
}: {
  moduleTypeId: string
  template: ModulePowerPortTemplate | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  useRowVersion("/api/module-power-port-templates/", open ? template : null)
  const saveObject = useSaveObject()
  const choices = useDcimChoices()
  const [name, setName] = useState("")
  const [type, setType] = useState("")
  const [maximumDraw, setMaximumDraw] = useState("")
  const [allocatedDraw, setAllocatedDraw] = useState("")

  useEffect(() => {
    if (!open) return
    setName(template?.name ?? "")
    setType(template?.type ?? "")
    setMaximumDraw(
      template?.maximum_draw != null ? String(template.maximum_draw) : ""
    )
    setAllocatedDraw(
      template?.allocated_draw != null ? String(template.allocated_draw) : ""
    )
    reset()
  }, [open, template, reset])

  const editing = !!template
  const watts = (v: string) => (v.trim() === "" ? null : Number(v))
  const mutation = useMutation({
    mutationFn: async () => {
      const payload = {
        module_type_id: moduleTypeId,
        name: name.trim(),
        type,
        maximum_draw: watts(maximumDraw),
        allocated_draw: watts(allocatedDraw),
      }
      const post = (n: string) =>
        saveObject<ModulePowerPortTemplate>({
          objectType: "api.modulepowerporttemplate",
          endpoint: "/api/module-power-port-templates/",
          id: template?.id,
          base: template,
          payload: { ...payload, name: n },
        })
      if (editing) {
        await post(payload.name)
        return { count: 1 }
      }
      return createEach(expandNameRange(payload.name), post)
    },
    onSuccess: ({ count }) => {
      qc.invalidateQueries({
        queryKey: ["mt-power-port-templates", moduleTypeId],
      })
      toast.success(
        editing
          ? "Template updated"
          : count > 1
            ? `Created ${count} templates`
            : "Template created"
      )
      onOpenChange(false)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            {editing ? "Edit power port template" : "Add power port template"}
          </DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
          className="grid gap-4"
        >
          <FormText
            label="Name"
            required
            autoFocus
            value={name}
            onChange={setName}
            mono
            placeholder="PSU{module}"
            hint="{module} → bay position at install · {position} → stack member"
            error={fieldErrors.name}
          />
          <ModuleNamePreview name={name} editing={editing} />
          <FormCombobox
            label="Type"
            value={type || null}
            onChange={(v) => setType(v ?? "")}
            noneLabel="No type"
            placeholder="Pick a type"
            searchPlaceholder="Search types…"
            emptyText="No types."
            options={choices.power_port_types}
            error={fieldErrors.type}
          />
          <div className="grid grid-cols-2 gap-3">
            <FormText
              label="Maximum draw (W)"
              type="number"
              value={maximumDraw}
              onChange={setMaximumDraw}
              placeholder="Optional"
              error={fieldErrors.maximum_draw}
            />
            <FormText
              label="Allocated draw (W)"
              type="number"
              value={allocatedDraw}
              onChange={setAllocatedDraw}
              placeholder="Optional"
              error={fieldErrors.allocated_draw}
            />
          </div>
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={mutation.isPending}
            submitLabel={editing ? "Save changes" : "Create template"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

function ModuleInterfaceTemplateDialog({
  moduleTypeId,
  template,
  open,
  onOpenChange,
}: {
  moduleTypeId: string
  template: ModuleInterfaceTemplate | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  useRowVersion("/api/module-interface-templates/", open ? template : null)
  const saveObject = useSaveObject()
  const choices = useDcimChoices()
  const [name, setName] = useState("")
  const [type, setType] = useState("")
  const [enabled, setEnabled] = useState(true)
  const [mgmtOnly, setMgmtOnly] = useState(false)

  useEffect(() => {
    if (!open) return
    setName(template?.name ?? "")
    setType(template?.type ?? "")
    setEnabled(template?.enabled ?? true)
    setMgmtOnly(template?.mgmt_only ?? false)
    reset()
  }, [open, template, reset])

  const editing = !!template
  const mutation = useMutation({
    mutationFn: async () => {
      const payload = {
        module_type_id: moduleTypeId,
        name: name.trim(),
        type,
        enabled,
        mgmt_only: mgmtOnly,
      }
      const post = (n: string) =>
        saveObject<ModuleInterfaceTemplate>({
          objectType: "api.moduleinterfacetemplate",
          endpoint: "/api/module-interface-templates/",
          id: editing ? template!.id : undefined,
          base: template,
          payload: { ...payload, name: n },
        })
      if (editing) {
        await post(payload.name)
        return { count: 1 }
      }
      // A [a-b] range fans out into one create per port, like the device-type
      // template dialog (the server expands too; this keeps the toast honest).
      return createEach(expandNameRange(payload.name), post)
    },
    onSuccess: ({ count }) => {
      qc.invalidateQueries({
        queryKey: ["mt-interface-templates", moduleTypeId],
      })
      qc.invalidateQueries({ queryKey: ["module-type", moduleTypeId] })
      toast.success(
        editing
          ? "Template updated"
          : count > 1
            ? `Created ${count} templates`
            : "Template created"
      )
      onOpenChange(false)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            {editing ? "Edit interface template" : "Add interface template"}
          </DialogTitle>
        </DialogHeader>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            mutation.mutate()
          }}
          className="grid gap-4"
        >
          <FormText
            label="Name"
            required
            autoFocus
            value={name}
            onChange={setName}
            mono
            placeholder="TenGigabitEthernet1/{module}/1"
            hint="{module} → bay position at install · {position} → stack member · [1-24] → one per port"
            error={fieldErrors.name}
          />
          <ModuleNamePreview name={name} editing={editing} />
          <FormCombobox
            label="Type"
            value={type || null}
            onChange={(v) => setType(v ?? "")}
            noneLabel="No type"
            placeholder="Pick a type"
            searchPlaceholder="Search types…"
            emptyText="No types."
            options={choices.interface_types}
            error={fieldErrors.type}
          />
          <div className="flex flex-wrap gap-x-6 gap-y-2">
            <FormCheckbox
              label="Enabled"
              checked={enabled}
              onChange={setEnabled}
            />
            <FormCheckbox
              label="Management only"
              checked={mgmtOnly}
              onChange={setMgmtOnly}
            />
          </div>
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={mutation.isPending}
            submitLabel={editing ? "Save changes" : "Create template"}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** Live feedback under the Name field: how many templates a [a-b] range
 * creates, and what the {module} / {position} tokens render as. */
function ModuleNamePreview({
  name,
  editing,
}: {
  name: string
  editing: boolean
}) {
  const trimmed = name.trim()
  if (!trimmed) return null
  const names = editing ? [trimmed] : expandNameRange(trimmed)
  const hasRange = !editing && names.length > 1
  const hasToken = /\{module\}|\{position(?::\d+)?\}/.test(trimmed)
  if (!hasRange && !hasToken) return null
  const render = (n: string) =>
    n.replace(/\{module\}/g, "1").replace(/\{position(?::\d+)?\}/g, "1")
  return (
    <p className="-mt-2 font-mono text-[11px] text-muted-foreground">
      {hasRange && (
        <>
          Creates {names.length} templates: {names[0]} …{" "}
          {names[names.length - 1]}
          <br />
        </>
      )}
      {hasToken && <>Installed in bay 1 on member 1: {render(names[0])}</>}
    </p>
  )
}
