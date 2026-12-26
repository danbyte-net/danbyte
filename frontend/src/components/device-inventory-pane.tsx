import { useEffect, useMemo, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  inventorySpeedSuggestions,
  INVENTORY_MEDIA_OPTIONS,
  api,
  bytesToUnit,
  formatBytes,
  INVENTORY_KIND_OPTIONS,
  unitToBytes,
  type InventoryItemKind,
  type InventoryItemRow,
  type InventoryMedia,
  type ManufacturerOption,
  type Paginated,
  type SnmpDriftItem,
  type Status,
  type StorageUnit,
} from "@/lib/api"
import type { Interface } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { ColumnDef } from "@tanstack/react-table"
import { Button } from "@/components/ui/button"
import { DataTable, selectionColumn } from "@/components/data-table"
import {
  buildInventoryItemColumns,
  CORES_PREFIX,
  coresOf,
  MEDIA_LABEL,
} from "@/components/columns/inventory-item-columns"
import { ComponentBulkBar } from "@/components/component-bulk-bar"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Section } from "@/components/ui/section"
import { useRegisterAddActions } from "@/components/device-add-actions"
import {
  FormCombobox,
  FormFooter,
  FormSelect,
  FormDate,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { NameRangeHint } from "@/components/name-range-hint"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { createEach, expandNameRange } from "@/lib/name-range"
import { useMe } from "@/lib/use-me"
import {
  PartHardwareFields,
  partFieldsFor,
} from "@/components/part-hardware-fields"
import { apiErrorToast } from "@/lib/api-toast"
import { formatMemory } from "@/lib/memory-size"
import { useRowVersion } from "@/lib/edit-conflict"
import { usePlanTarget, useSaveObject } from "@/lib/save-object"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import {
  factsOf,
  factsPayload,
  NO_FACTS,
  TransceiverFactFields,
} from "@/components/transceiver-dialog"
import type { TransceiverFacts } from "@/components/transceiver-dialog"

/** "CPU1" → "CPU2", "DIMM A1" → "DIMM A2", "Bay 9" → "Bay 10"; a name with no
 * trailing number is left alone. */
function nextName(value: string): string {
  const m = /^(.*?)(\d+)$/.exec(value.trim())
  if (!m) return value
  const width = m[2].length
  return `${m[1]}${String(Number(m[2]) + 1).padStart(width, "0")}`
}

/** The model text without the "36 x " count prefix; the count is shown as
 * cores, so it must not read twice. */
function modelOf(item: InventoryItemRow): string {
  return item.description.replace(CORES_PREFIX, "").trim() || item.part_id
}

function mostCommon(values: string[]): string {
  const counts = new Map<string, number>()
  for (const v of values) if (v) counts.set(v, (counts.get(v) ?? 0) + 1)
  let best = ""
  let n = 0
  for (const [v, c] of counts) if (c > n) [best, n] = [v, c]
  return best
}

/** "2 × 2 TB · 8 × 10 TB": one count per distinct size, smallest first, the
 * same as the spec sheet. A multiplier over the most common size read
 * "10 × 2 TB" for two 2 TB and eight 10 TB disks. With `media`, mixed media
 * name each group ("2 × 2 TB SSD"); parts with no size count at the end. */
function sizeMix(
  items: InventoryItemRow[],
  fmt: (n: number) => string,
  media?: Record<string, string>
): string {
  const sized = items.filter((i) => i.capacity_bytes)
  if (!sized.length) return ""
  const mixed = !!media && new Set(sized.map((i) => i.media)).size > 1
  const groups = new Map<string, { n: number; min: number; label: string }>()
  for (const i of sized) {
    const size = fmt(i.capacity_bytes ?? 0)
    const medium = mixed ? (media[i.media] ?? "") : ""
    const key = `${size}\u0000${medium}`
    const g = groups.get(key)
    if (g) {
      g.n += 1
      g.min = Math.min(g.min, i.capacity_bytes ?? 0)
    } else {
      groups.set(key, {
        n: 1,
        min: i.capacity_bytes ?? 0,
        label: medium ? `${size} ${medium}` : size,
      })
    }
  }
  const bits = [...groups.values()]
    .sort((a, b) => a.min - b.min || a.label.localeCompare(b.label))
    .map((g) => `${g.n} × ${g.label}`)
  const unsized = items.length - sized.length
  if (unsized) bits.push(`${unsized} more`)
  return bits.join(" · ")
}

/** What the parts add up to - the same figures the hardware spec sheet
 * prints: sockets and cores, total memory, total storage. */
function hardwareTotals(items: InventoryItemRow[]) {
  const cpus = items.filter((i) => i.kind === "cpu")
  const rams = items.filter((i) => i.kind === "ram")
  const disks = items.filter((i) => i.kind === "disk")
  const cores = cpus.reduce((n, i) => n + coresOf(i), 0)
  const sum = (rows: InventoryItemRow[]) =>
    rows.reduce((n, i) => n + (i.capacity_bytes ?? 0), 0)
  const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`
  const join = (...bits: string[]) => bits.filter(Boolean).join(" · ")
  const tiles: { label: string; value: string; hint: string }[] = []
  if (cpus.length)
    tiles.push({
      label: "CPU",
      value: cores ? `${cores} cores` : plural(cpus.length, "CPU"),
      hint: join(
        cores ? plural(cpus.length, "socket") : "",
        mostCommon(cpus.map((i) => i.speed)),
        mostCommon(cpus.map(modelOf))
      ),
    })
  if (rams.length) {
    const mix = sizeMix(rams, (n) => formatMemory(n))
    tiles.push({
      label: "Memory",
      value:
        formatMemory(rams.map((i) => i.capacity_bytes)) ||
        plural(rams.length, "module"),
      hint: join(
        mix || plural(rams.length, "module"),
        mostCommon(rams.map((i) => i.speed))
      ),
    })
  }
  if (disks.length) {
    const mix = sizeMix(disks, (n) => formatBytes(n), MEDIA_LABEL)
    // One medium for all is said once after the sizes; mixed media are
    // named per size in the mix instead.
    const oneMedium =
      new Set(disks.filter((i) => i.capacity_bytes).map((i) => i.media)).size <=
      1
    tiles.push({
      label: "Storage",
      value: formatBytes(sum(disks)) || plural(disks.length, "disk"),
      hint: join(
        mix || plural(disks.length, "disk"),
        oneMedium
          ? (MEDIA_LABEL[mostCommon(disks.map((i) => i.media))] ?? "")
          : ""
      ),
    })
  }
  return tiles
}

/** Serial-tracked physical parts on the device - disks, CPUs, RAM, PSUs,
 * fans, discrete SFPs. Parts can nest one level visually (children indent
 * under their parent). */
export function DeviceInventoryPane({ deviceId }: { deviceId: string }) {
  const { canDo } = useMe()
  const canWrite = canDo("device", "change")
  const canViewTypes = canDo("accessorytype", "view")
  const qc = useQueryClient()
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<InventoryItemRow | null>(null)
  // Bulk selection - tick rows, the shared bulk bar floats up.
  const [selected, setSelected] = useState<InventoryItemRow[]>([])

  const q = useQuery({
    queryKey: ["device-inventory", deviceId],
    queryFn: () =>
      api<Paginated<InventoryItemRow>>(
        `/api/inventory-items/?device=${deviceId}&page_size=500`
      ),
  })
  const del = useMutation({
    mutationFn: (id: string) =>
      api<void>(`/api/inventory-items/${id}/`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["device-inventory", deviceId] })
      // Removing a part turns any drift about it into a "new part" row.
      qc.invalidateQueries({ queryKey: ["device-snmp-drift", deviceId] })
    },
    onError: (err) => apiErrorToast(err),
  })
  const delMutate = del.mutate

  // Observed hardware health for this device, grouped by part - shares the
  // drift query the Monitoring tab uses, so no extra polling.
  const drift = useQuery({
    queryKey: ["device-snmp-drift", deviceId],
    queryFn: () =>
      api<{ drift: SnmpDriftItem[] }>(
        `/api/monitoring/devices/${deviceId}/snmp/drift/`
      ),
  })
  const driftByPart = useMemo(() => {
    const map = new Map<string, SnmpDriftItem[]>()
    for (const d of drift.data?.drift ?? []) {
      if (d.kind !== "part_status") continue
      map.set(d.part_id, [...(map.get(d.part_id) ?? []), d])
    }
    return map
  }, [drift.data])

  // Roots first, children directly under their parent. Memoised: a fresh
  // array each render changes DataTable's `data` identity, which re-fires its
  // selection effect and locks the pane in a render loop.
  const items = q.data?.results ?? []
  const ordered = useMemo(() => {
    const rows = q.data?.results ?? []
    const roots = rows.filter((i) => !i.parent)
    return roots.flatMap((r) => [
      r,
      ...rows.filter((i) => i.parent?.id === r.id),
    ])
  }, [q.data])
  const totals = useMemo(() => hardwareTotals(ordered), [ordered])

  useRegisterAddActions(
    "inventory",
    canWrite
      ? [{ label: "Inventory part", onClick: () => setAdding(true) }]
      : []
  )

  // The one inventory column factory, with this pane's selection, drift
  // and row actions.
  const columns = useMemo<ColumnDef<InventoryItemRow, unknown>[]>(
    () => [
      ...(canWrite ? [selectionColumn<InventoryItemRow>()] : []),
      ...buildInventoryItemColumns({
        driftFor: (id) => driftByPart.get(id) ?? [],
        // A transceiver's part ID opens its part on the Pluggables page.
        linkTypes: canViewTypes,
        actions: canWrite
          ? { onEdit: setEditing, onDelete: (r) => delMutate(r.id) }
          : undefined,
      }),
      // Memoised: an inline array is a new identity every render, which makes
      // DataTable's selection effect loop and locks the pane up.
    ],
    [canWrite, canViewTypes, delMutate, driftByPart]
  )

  return (
    <Section title="Inventory" count={items.length}>
      {q.isError ? (
        <QueryError error={q.error} />
      ) : q.isLoading ? (
        <Loading />
      ) : items.length === 0 ? (
        <p className="p-4 text-sm text-muted-foreground">
          No inventory items - serial-tracked parts (disks, PSUs, fans, CPUs,
          transceivers) live here.
        </p>
      ) : (
        <>
          {totals.length > 0 && (
            <div className="grid grid-cols-1 gap-3 px-4 pt-3 pb-1 sm:grid-cols-3">
              {totals.map((t) => (
                <div
                  key={t.label}
                  className="rounded-lg border border-border bg-card px-3 py-2"
                >
                  <div className="text-[11px] tracking-wide text-muted-foreground uppercase">
                    {t.label}
                  </div>
                  <div className="num text-lg font-semibold">{t.value}</div>
                  {t.hint && (
                    <div className="truncate text-xs text-muted-foreground">
                      {t.hint}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
          <DataTable
            data={ordered}
            columns={columns}
            tableId="device-inventory"
            searchable
            searchPlaceholder="Search parts…"
            onSelectedRowsChange={setSelected}
          />
        </>
      )}

      {canWrite && (
        <ComponentBulkBar
          endpoint="/api/inventory-items/"
          kindLabel="part"
          selected={selected}
          onCleared={() => setSelected([])}
          invalidate={[
            ["device-inventory", deviceId],
            // Bulk status edits resolve drift as surely as single ones.
            ["device-snmp-drift", deviceId],
          ]}
          fields={[
            {
              key: "status_id",
              label: "Status",
              kind: "status",
              statusModel: "inventoryitem",
            },
            {
              key: "kind",
              label: "Kind",
              kind: "options",
              options: INVENTORY_KIND_OPTIONS,
            },
            {
              key: "media",
              label: "Media",
              kind: "options",
              options: INVENTORY_MEDIA_OPTIONS,
              hint: "disks only",
            },
            { key: "capacity_bytes", label: "Capacity", kind: "bytes" },
            {
              key: "speed",
              label: "Speed",
              kind: "text",
              // Mixed selections can span kinds, so offer every known value.
              suggestions: inventorySpeedSuggestions(),
            },
            { key: "slot", label: "Slot", kind: "text" },
            { key: "part_id", label: "Part ID", kind: "text" },
            { key: "order_ref", label: "Order reference", kind: "text" },
            { key: "expected_on", label: "Expected on", kind: "date" },
            { key: "description", label: "Description", kind: "text" },
          ]}
          tags
        />
      )}

      <InventoryItemDialog
        deviceId={deviceId}
        item={editing}
        siblings={items}
        open={adding || !!editing}
        onOpenChange={(o) => {
          if (!o) {
            setAdding(false)
            setEditing(null)
          }
        }}
      />
    </Section>
  )
}

/** Create/edit one physical part. Exported so the photo faceplate can open the
 * real editor for a bay marker instead of duplicating the form. */
export function InventoryItemDialog({
  deviceId,
  item,
  siblings,
  initialName,
  open,
  onOpenChange,
}: {
  deviceId: string
  item: InventoryItemRow | null
  siblings: InventoryItemRow[]
  /** Name to pre-fill when creating - the bay marker that was clicked. */
  initialName?: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  useRowVersion("/api/inventory-items/", open ? item : null)
  const saveObject = useSaveObject()
  const isPlanning = !!usePlanTarget()
  const [name, setName] = useState("")
  const [parentId, setParentId] = useState<string | null>(null)
  const [manufacturerId, setManufacturerId] = useState<string | null>(null)
  const [partId, setPartId] = useState("")
  const [serial, setSerial] = useState("")
  const [assetTag, setAssetTag] = useState("")
  const [orderRef, setOrderRef] = useState("")
  const [expectedOn, setExpectedOn] = useState("")
  const [kind, setKind] = useState<InventoryItemKind>("other")
  const [media, setMedia] = useState<InventoryMedia>("")
  const [capacity, setCapacity] = useState("")
  const [capacityUnit, setCapacityUnit] = useState<StorageUnit>("GB")
  const [speed, setSpeed] = useState("")
  const [slot, setSlot] = useState("")
  const [cores, setCores] = useState("")
  const [description, setDescription] = useState("")
  const [statusId, setStatusId] = useState<string | null>(null)
  // A transceiver's port and facts (docs/dcim/inventory.md → Transceivers).
  const [interfaceId, setInterfaceId] = useState<string | null>(null)
  const [facts, setFacts] = useState<TransceiverFacts>(NO_FACTS)
  // "Add another": save, then stay open with the next name in the sequence
  // and the serial cleared - a rack of identical disks is one dialog.
  const againRef = useRef(false)

  useEffect(() => {
    if (!open) return
    setName(item?.name ?? initialName ?? "")
    setParentId(item?.parent?.id ?? null)
    setManufacturerId(item?.manufacturer?.id ?? null)
    setPartId(item?.part_id ?? "")
    setSerial(item?.serial_number ?? "")
    setAssetTag(item?.asset_tag ?? "")
    setOrderRef(item?.order_ref ?? "")
    setExpectedOn(item?.expected_on ?? "")
    setKind(item?.kind ?? "other")
    setMedia(item?.media ?? "")
    const cap = bytesToUnit(item?.capacity_bytes ?? null)
    setCapacity(cap.value)
    setCapacityUnit(cap.unit)
    setSpeed(item?.speed ?? "")
    setSlot(item?.slot ?? "")
    setCores(item?.cores != null ? String(item.cores) : "")
    setDescription(item?.description ?? "")
    setStatusId(item?.status?.id ?? null)
    setInterfaceId(item?.interface?.id ?? null)
    setFacts(factsOf(item))
    reset()
  }, [open, item, initialName, reset])

  const manufacturers = useQuery({
    queryKey: ["manufacturers-picker"],
    queryFn: () => apiAll<ManufacturerOption>("/api/manufacturers/?picker=1"),
    enabled: open,
    staleTime: 10 * 60_000,
  })
  const statuses = useQuery({
    queryKey: ["statuses", "inventoryitem"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=inventoryitem&picker=1"),
    enabled: open,
    staleTime: 5 * 60_000,
  })

  const isTransceiver = kind === "transceiver"
  const choices = useDcimChoices()
  const ports = useQuery({
    queryKey: ["interfaces-of", deviceId],
    queryFn: () => apiAll<Interface>(`/api/interfaces/?device=${deviceId}`),
    enabled: open && isTransceiver,
    staleTime: 60_000,
  })
  const portOptions = useMemo(() => {
    const pluggable = new Set(choices.pluggable_interface_types)
    return (ports.data?.results ?? [])
      .filter(
        (i) =>
          pluggable.has(i.type) &&
          (!i.transceiver || i.transceiver.id === item?.id)
      )
      .map((i) => ({ value: i.id, label: i.name }))
  }, [ports.data, choices.pluggable_interface_types, item?.id])

  const editing = !!item
  const mutation = useMutation({
    mutationFn: () => {
      const payload = {
        device_id: deviceId,
        name: name.trim(),
        parent_id: parentId,
        manufacturer_id: manufacturerId,
        part_id: partId.trim(),
        serial_number: serial.trim(),
        asset_tag: assetTag.trim(),
        order_ref: orderRef.trim(),
        expected_on: expectedOn || null,
        kind,
        // Only fields the kind carries are sent from the form; a hidden
        // field keeps the row's stored value so an edit of a Redfish-synced
        // part never wipes facts the BMC wrote.
        media: partFieldsFor(kind).media ? media : "",
        capacity_bytes: partFieldsFor(kind).capacity
          ? unitToBytes(capacity, capacityUnit)
          : (item?.capacity_bytes ?? null),
        speed: partFieldsFor(kind).speed ? speed.trim() : (item?.speed ?? ""),
        slot: slot.trim(),
        cores: partFieldsFor(kind).cores
          ? cores.trim()
            ? Number(cores)
            : null
          : (item?.cores ?? null),
        description: description.trim(),
        status_id: statusId,
        // Only a transceiver sits in a port.
        interface_id: isTransceiver ? interfaceId : null,
        ...(isTransceiver ? factsPayload(facts) : {}),
      }
      if (editing)
        return saveObject<InventoryItemRow>({
          objectType: "api.inventoryitem",
          endpoint: "/api/inventory-items/",
          id: item!.id,
          base: item,
          payload,
        }).then(() => ({ count: 1 }))
      // A [a-b] range in the name fans out - "Disk[1-5]" adds five bays. In plan
      // mode saveObject stages one create per expanded name.
      const names = expandNameRange(payload.name)
      if (names.length > 1 && isPlanning)
        return saveObject<InventoryItemRow>({
          objectType: "api.inventoryitem",
          endpoint: "/api/inventory-items/",
          payload,
          names,
        }).then(() => ({ count: names.length }))
      return createEach(names, (n) =>
        saveObject<InventoryItemRow>({
          objectType: "api.inventoryitem",
          endpoint: "/api/inventory-items/",
          payload: { ...payload, name: n },
        })
      ).then(({ count }) => ({ count }))
    },
    onSuccess: ({ count }) => {
      qc.invalidateQueries({ queryKey: ["device-inventory", deviceId] })
      // Setting a part's status to what SNMP observed resolves its drift, so
      // the pill and the faceplate ring have to be re-asked - otherwise they
      // sit stale until React Query happens to refetch.
      qc.invalidateQueries({ queryKey: ["device-snmp-drift", deviceId] })
      // 3D hardware markers wear the part's status via /face-ports/ - recolour
      // them too, not just the inventory-backed 2D markers.
      qc.invalidateQueries({ queryKey: ["device-face-ports", deviceId] })
      qc.invalidateQueries({ queryKey: ["interfaces-of", deviceId] })
      qc.invalidateQueries({ queryKey: ["device-leds"] })
      toast.success(
        editing
          ? "Part updated"
          : count > 1
            ? `${count} parts added`
            : "Part added"
      )
      if (againRef.current && !editing) {
        againRef.current = false
        setName(nextName(name))
        setSlot(nextName(slot))
        setSerial("")
        setAssetTag("")
        return
      }
      onOpenChange(false)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const parentOptions = siblings
    .filter((s) => s.id !== item?.id && !s.parent) // one visual level
    .map((s) => ({ value: s.id, label: s.name }))

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size="xl">
        <DialogHeader>
          <DialogTitle>{editing ? "Edit part" : "Add part"}</DialogTitle>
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
            placeholder="Disk[1-5]"
            hint={
              editing ? undefined : "a [1-5] range adds one part per number"
            }
            error={fieldErrors.name}
          />
          <NameRangeHint name={name} editing={editing} noun="parts" />
          <FormText
            label="Description"
            value={description}
            onChange={setDescription}
            placeholder="notes about this part"
            error={fieldErrors.description}
          />
          <div className="grid grid-cols-2 gap-3">
            <FormSelect
              label="Kind"
              value={kind}
              onChange={(v) => v && setKind(v as InventoryItemKind)}
              options={INVENTORY_KIND_OPTIONS}
              error={fieldErrors.kind}
            />
            <FormCombobox
              label="Status"
              value={statusId}
              onChange={setStatusId}
              noneLabel="No status"
              placeholder="Select a status…"
              options={(statuses.data?.results ?? []).map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              error={fieldErrors.status_id}
            />
          </div>
          <PartHardwareFields
            kind={kind}
            media={media}
            onMedia={(v) => setMedia(v as InventoryMedia)}
            speed={speed}
            onSpeed={setSpeed}
            capacity={capacity}
            onCapacity={setCapacity}
            capacityUnit={capacityUnit}
            onCapacityUnit={setCapacityUnit}
            slot={slot}
            onSlot={setSlot}
            cores={cores}
            onCores={setCores}
            errors={fieldErrors}
          />
          {isTransceiver && (
            <>
              <FormCombobox
                label="Port"
                hint="optional"
                value={interfaceId}
                onChange={setInterfaceId}
                noneLabel="Not in a port"
                placeholder="Not in a port"
                searchPlaceholder="Search ports…"
                emptyText="No free transceiver ports."
                options={portOptions}
                error={fieldErrors.interface_id}
              />
              <TransceiverFactFields
                value={facts}
                onChange={setFacts}
                errors={fieldErrors}
              />
            </>
          )}
          <div className="grid grid-cols-2 gap-3">
            <FormCombobox
              label="Parent part"
              hint="optional"
              value={parentId}
              onChange={setParentId}
              noneLabel="Top level"
              placeholder="Top level"
              searchPlaceholder="Search parts…"
              emptyText="No other parts."
              options={parentOptions}
              error={fieldErrors.parent_id}
            />
            <FormCombobox
              label="Manufacturer"
              hint="optional"
              value={manufacturerId}
              onChange={setManufacturerId}
              noneLabel="No manufacturer"
              placeholder="No manufacturer"
              searchPlaceholder="Search…"
              emptyText="No manufacturers."
              options={(manufacturers.data?.results ?? []).map((m) => ({
                value: m.id,
                label: m.name,
              }))}
              error={fieldErrors.manufacturer_id}
            />
          </div>
          <div className="grid grid-cols-3 gap-3">
            <FormText
              label="Part ID"
              value={partId}
              onChange={setPartId}
              mono
              error={fieldErrors.part_id}
            />
            <FormText
              label="Serial"
              value={serial}
              onChange={setSerial}
              mono
              error={fieldErrors.serial_number}
            />
            <FormText
              label="Asset tag"
              value={assetTag}
              onChange={setAssetTag}
              mono
              error={fieldErrors.asset_tag}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <FormText
              label="Order reference"
              value={orderRef}
              onChange={setOrderRef}
              mono
              error={fieldErrors.order_ref}
            />
            <FormDate
              label="Expected on"
              value={expectedOn}
              onChange={setExpectedOn}
              error={fieldErrors.expected_on}
            />
          </div>
          <FormFooter
            onCancel={() => onOpenChange(false)}
            submitting={mutation.isPending}
            submitLabel={editing ? "Save changes" : "Add part"}
            secondary={
              editing ? undefined : (
                <Button
                  type="button"
                  variant="outline"
                  disabled={mutation.isPending || !name.trim()}
                  onClick={() => {
                    againRef.current = true
                    mutation.mutate()
                  }}
                >
                  Add another
                </Button>
              )
            }
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
