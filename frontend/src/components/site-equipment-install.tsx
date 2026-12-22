import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { SiteEquipmentRow } from "@/lib/api"
import {
  rowErrors,
  useEquipmentChanged,
  useSiteRacks,
  useStatusOptions,
} from "@/lib/site-equipment"
import type { RowErrors } from "@/lib/site-equipment"
import { equipmentPlace } from "@/components/columns/site-equipment-columns"
import {
  FormFooter,
  FormStatusSelect,
  useFieldErrors,
} from "@/components/forms"
import { RackUnitSelect } from "@/components/rack-unit-select"
import type { UnitSize, UnitSpot } from "@/components/rack-unit-select"
import { Combobox } from "@/components/ui/combobox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"

interface Place {
  rackId: string | null
  spot: UnitSpot | null
}

const sizeOf = (r: SiteEquipmentRow): UnitSize => ({
  height: r.u_height,
  halfWidth: r.half_width,
  fullDepth: r.full_depth,
})

/** Devices going into service: the status they take, and a rack position for
 * those without one - which may stay empty. */
export function InstallDialog({
  siteId,
  siteName,
  rows,
  onClose,
  onDone,
}: {
  siteId: string
  siteName: string
  rows: SiteEquipmentRow[]
  onClose: () => void
  onDone: () => void
}) {
  const changed = useEquipmentChanged()
  const racks = useSiteRacks(siteId)
  const statuses = useStatusOptions("device").filter((s) => !s.is_planned)
  const [pick, setPick] = useState<string | null | undefined>()
  // The tenant's default status for devices is the one in service.
  const statusId =
    pick === undefined
      ? (statuses.find((s) => s.default_for.includes("device"))?.id ?? null)
      : pick
  const [places, setPlaces] = useState<Record<string, Place>>(() =>
    Object.fromEntries(
      rows
        .filter((r) => r.needs_position)
        .map((r) => [r.id, { rackId: r.rack?.id ?? null, spot: null }])
    )
  )
  const [errors, setErrors] = useState<RowErrors>({})
  const put = (id: string, place: Place) =>
    setPlaces((prev) => ({ ...prev, [id]: place }))
  const open = Object.values(places).filter((p) => !p.rackId || !p.spot).length

  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const save = useMutation({
    mutationFn: () =>
      api<{ updated: number }>(`/api/sites/${siteId}/equipment/install/`, {
        method: "POST",
        body: JSON.stringify({
          status_id: statusId,
          rows: rows.map((r) => {
            const { rackId, spot } = places[r.id] ?? {}
            return {
              id: r.id,
              ...(rackId && {
                rack_id: rackId,
                position: spot?.position ?? null,
                ...(spot?.side && { rack_side: spot.side }),
              }),
            }
          }),
        }),
      }),
    onSuccess: (r) => {
      toast.success(`Installed ${r.updated}`)
      changed()
      onDone()
    },
    onError: (e) => {
      setErrors(rowErrors(e))
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="3xl">
        <DialogHeader>
          <DialogTitle>Installed</DialogTitle>
          <DialogDescription>{siteName}</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            setErrors({})
            reset()
            save.mutate()
          }}
        >
          <div className="max-h-[50vh] overflow-y-auto">
            <SimpleTable
              data={rows}
              getRowKey={(r) => r.id}
              columns={[
                {
                  id: "name",
                  header: "Name",
                  flex: true,
                  cell: (r) => (
                    <div className="grid">
                      <span className="truncate font-medium">{r.name}</span>
                      {Object.values(errors[r.id] ?? {}).map((e) => (
                        <span
                          key={e}
                          className="text-[11px] whitespace-normal text-destructive"
                        >
                          {e}
                        </span>
                      ))}
                    </div>
                  ),
                },
                {
                  id: "rack",
                  header: "Rack",
                  cell: (r) => {
                    if (!(r.id in places))
                      return (
                        <span className="text-xs">
                          {equipmentPlace(r) || "-"}
                        </span>
                      )
                    return (
                      <Combobox
                        className="w-44"
                        aria-label={`Rack of ${r.name}`}
                        value={places[r.id].rackId}
                        onChange={(v) => put(r.id, { rackId: v, spot: null })}
                        options={racks.map((x) => ({
                          value: x.id,
                          label: x.name,
                        }))}
                        noneLabel="Not set"
                        placeholder="Not set"
                        searchPlaceholder="Search racks…"
                        emptyText="No racks at this site."
                      />
                    )
                  },
                },
                {
                  id: "position",
                  header: "Position",
                  cell: (r) => {
                    if (!(r.id in places)) return null
                    const { rackId, spot } = places[r.id]
                    return (
                      <div className="w-40">
                        <RackUnitSelect
                          label={`Position of ${r.name}`}
                          rack={racks.find((x) => x.id === rackId) ?? null}
                          size={sizeOf(r)}
                          value={spot}
                          onChange={(v) => put(r.id, { rackId, spot: v })}
                          exclude={r.id}
                          also={rows.flatMap((o) => {
                            const p = o.id === r.id ? undefined : places[o.id]
                            return p?.spot && p.rackId === rackId
                              ? [{ ...p.spot, name: o.name, size: sizeOf(o) }]
                              : []
                          })}
                        />
                      </div>
                    )
                  },
                },
              ]}
            />
          </div>
          <FormStatusSelect
            value={statusId}
            onChange={setPick}
            options={statuses}
            noneLabel="None"
            error={fieldErrors.status_id}
          />
          <FormFooter
            writes="POST /api/sites/{}/equipment/install/"
            onCancel={onClose}
            submitting={save.isPending}
            submitLabel={`Install ${rows.length}`}
            submittingLabel="Saving…"
            secondary={
              open > 0 && (
                <span className="text-xs whitespace-nowrap text-muted-foreground">
                  {open} without a position
                </span>
              )
            }
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
