import { useEffect, useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  type FrontPort,
  type FrontPortWritePayload,
  type RearPort,
  type TagOption,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  FormSection,
  FormCheckbox,
  Field,
  FormFooter,
  FormSelect,
  FormText,
  useFieldErrors,
  FormCombobox,
} from "@/components/forms"
import { TagMultiSelect } from "@/components/cells/tag-multi-select"
import { NameRangeHint } from "@/components/name-range-hint"
import { createEach, expandNameRange } from "@/lib/name-range"
import { useDcimChoices } from "@/lib/use-dcim-choices"
import { useStrandModelling } from "@/components/fiber/use-fiber-palette"
import { useRowVersion } from "@/lib/edit-conflict"
import { usePlanTarget, useSaveObject } from "@/lib/save-object"
import { apiErrorToast } from "@/lib/api-toast"
import { invalidatePortCounts } from "@/lib/port-utilization"
import { syncPortReservation } from "@/components/port-reservation-dialog"

export interface FrontPortFormProps {
  port?: FrontPort
  /** Device this port belongs to (locked - ports are added from a device). */
  deviceId: string
  onSaved: (p: FrontPort) => void
  onCancel: () => void
}

export function FrontPortForm({
  port,
  deviceId,
  onSaved,
  onCancel,
}: FrontPortFormProps) {
  const isEdit = !!port
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  useRowVersion("/api/front-ports/", port)
  const saveObject = useSaveObject()
  const planning = !!usePlanTarget()

  const [name, setName] = useState(port?.name ?? "")
  const [label, setLabel] = useState(port?.label ?? "")
  const [rearPortId, setRearPortId] = useState<string | null>(
    port?.rear_port.id ?? null
  )
  const [position, setPosition] = useState(
    port?.rear_port_position != null ? String(port.rear_port_position) : "1"
  )
  const [type, setType] = useState(port?.type ?? "")
  const [positions, setPositions] = useState(
    port?.positions != null ? String(port.positions) : "1"
  )
  const [markConnected, setMarkConnected] = useState(
    port?.mark_connected ?? false
  )
  const [reserved, setReserved] = useState(!!port?.reservation)
  const [reserveNote, setReserveNote] = useState(port?.reservation?.note ?? "")
  const [description, setDescription] = useState(port?.description ?? "")
  const [tagIds, setTagIds] = useState<number[]>(
    port?.tags.map((t) => t.id) ?? []
  )
  const { front_port_types, connector_fibers } = useDcimChoices()
  const modelling = useStrandModelling()
  const showFibres = modelling === "accurate"

  useEffect(() => {
    if (!port) return
    setName(port.name)
    setRearPortId(port.rear_port.id)
    setPosition(String(port.rear_port_position))
    setType(port.type)
    setPositions(String(port.positions))
    setMarkConnected(port.mark_connected ?? false)
    setReserved(!!port.reservation)
    setReserveNote(port.reservation?.note ?? "")
    setDescription(port.description ?? "")
    setTagIds(port.tags.map((t) => t.id))
    reset()
  }, [port, reset])

  // Picking a known connector pre-fills the fibre count (editable after).
  const onTypeChange = (v: string | null) => {
    const next = v ?? ""
    setType(next)
    const fibres = connector_fibers[next]
    if (fibres) setPositions(String(fibres))
  }
  // Keep the current value pickable even if it isn't a standard connector.
  const typeOptions = useMemo(() => {
    const opts = front_port_types.map((c) => ({
      value: c.value,
      label: c.label,
    }))
    if (type && !opts.some((o) => o.value === type))
      opts.unshift({ value: type, label: type })
    return opts
  }, [front_port_types, type])

  const rearPorts = useQuery({
    queryKey: ["rear-ports-picker", deviceId],
    queryFn: () => apiAll<RearPort>(`/api/rear-ports/?device=${deviceId}`),
    staleTime: 60_000,
  })
  const tags = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => apiAll<TagOption>("/api/tags/"),
    staleTime: 10 * 60_000,
  })

  const rearOptions = rearPorts.data?.results ?? []
  const selectedRear = rearOptions.find((r) => r.id === rearPortId)
  // Strand options follow the chosen rear port's position count.
  const positionOptions = useMemo(() => {
    const n = selectedRear?.positions ?? 1
    return Array.from({ length: n }, (_, i) => ({
      value: String(i + 1),
      label: String(i + 1),
    }))
  }, [selectedRear])

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: FrontPortWritePayload = {
        device_id: deviceId,
        name: name.trim(),
        label: label.trim(),
        rear_port_id: rearPortId ?? "",
        rear_port_position: position.trim() === "" ? 1 : Number(position),
        positions: positions.trim() === "" ? 1 : Number(positions),
        type: type.trim(),
        mark_connected: markConnected,
        description: description.trim(),
        tag_ids: tagIds,
      }
      if (isEdit)
        return saveObject<FrontPort>({
          objectType: "api.frontport",
          endpoint: "/api/front-ports/",
          id: port!.id,
          base: port,
          payload,
        }).then((saved) => ({ saved, count: 1 }))
      // A range fans out, and each port takes the NEXT rear strand - front
      // ports are the one component where the range has to advance a second
      // field, because two of them may not share a strand. "Front[1-24]" from
      // strand 1 wires a 24-strand trunk straight through, which is how a
      // patch panel is actually built.
      // Splitter outputs all share position 1, so they don't advance.
      const names = expandNameRange(payload.name)
      const width = selectedRear?.is_splitter ? 0 : (payload.positions ?? 1)
      const start = payload.rear_port_position ?? 1
      const bodyFor = (n: string, i: number) => ({
        ...payload,
        name: n,
        rear_port_position: start + i * width,
      })
      // Planning stages the whole range in one call: the helper throws once the
      // first body is recorded, so posting them one by one would plan a single
      // port and quietly drop the other 23.
      if (planning && names.length > 1)
        return saveObject<FrontPort>({
          objectType: "api.frontport",
          endpoint: "/api/front-ports/",
          payload: bodyFor(names[0], 0),
          bodies: names.map(bodyFor),
        }).then((saved) => ({ saved, count: names.length }))
      return createEach(names, (n) =>
        saveObject<FrontPort>({
          objectType: "api.frontport",
          endpoint: "/api/front-ports/",
          payload: bodyFor(n, names.indexOf(n)),
        })
      ).then(({ last, count }) => ({ saved: last, count }))
    },
    onSuccess: async ({ saved, count }) => {
      // The hold is its own API object riding alongside the port row.
      // Awaited (not fire-and-forget) so the invalidations below can't race
      // it - a reservation written after the refetch left the row looking
      // unchanged until the cache went stale.
      if (count === 1 && !planning && !saved.cable && !markConnected) {
        try {
          await syncPortReservation({
            kind: "front_port",
            portId: saved.id,
            existing: port?.reservation ?? null,
            reserved,
            note: reserveNote.trim(),
          })
        } catch (err) {
          apiErrorToast(err, "Saved, but the reservation didn't update")
        }
      }
      // The faceplate paints ports from their cable state, so it goes stale
      // on a reservation change too.
      qc.invalidateQueries({ queryKey: ["device-face-ports"] })
      qc.invalidateQueries({ queryKey: ["port-reservations"] })
      qc.invalidateQueries({ queryKey: ["device-front-ports", deviceId] })
      // A front port consumes a rear strand - refresh rear views too.
      qc.invalidateQueries({ queryKey: ["device-rear-ports", deviceId] })
      invalidatePortCounts(qc)
      toast.success(
        isEdit
          ? `Updated ${saved.name}`
          : count > 1
            ? `Created ${count} front ports`
            : `Created ${saved.name}`
      )
      onSaved(saved)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const noRearPorts = !rearPorts.isLoading && rearOptions.length === 0

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        mutation.mutate()
      }}
      className="@container grid gap-4"
    >
      {noRearPorts && (
        <p className="rounded-md border border-border bg-muted/40 px-3 py-2 text-[13px] text-muted-foreground">
          Add a rear port first - a front port maps to a rear-port strand.
        </p>
      )}
      <FormSection title="Front port" card>
        <FormText
          label="Name"
          required
          autoFocus={!isEdit}
          value={name}
          onChange={setName}
          mono
          placeholder="Front[1-24]"
          hint={
            isEdit
              ? undefined
              : "a [1-24] range adds one port per number, each on the next strand"
          }
          error={fieldErrors.name}
        />
        <FormText
          label="Label"
          hint="Printed name, e.g. X1-P1"
          value={label}
          onChange={setLabel}
          mono
          error={fieldErrors.label}
        />
        <NameRangeHint name={name} editing={isEdit} noun="front ports" />
        <div className="grid gap-3 @md:grid-cols-2">
          <FormCombobox
            label="Rear port"
            required
            value={rearPortId}
            onChange={(v) => {
              setRearPortId(v)
              setPosition("1")
            }}
            placeholder="Pick a rear port"
            options={rearOptions.map((r) => ({
              value: r.id,
              label: `${r.name} (${r.positions}p)`,
            }))}
            error={fieldErrors.rear_port_id}
            searchPlaceholder="Search rear ports…"
            emptyText="No rear ports."
          />
          <FormSelect
            label={showFibres ? "Start strand" : "Strand"}
            value={position}
            onChange={(v) => setPosition(v ?? "1")}
            options={positionOptions}
            error={fieldErrors.rear_port_position}
          />
        </div>
        <div className="grid gap-3 @md:grid-cols-2">
          <FormSelect
            label="Type / connector"
            value={type || null}
            onChange={onTypeChange}
            placeholder="8p8c, lc, mpo…"
            options={typeOptions}
            error={fieldErrors.type}
          />
          {showFibres && (
            <FormText
              label="Fibres"
              type="number"
              min={1}
              value={positions}
              onChange={setPositions}
              placeholder="1"
              error={fieldErrors.positions}
              hint="Strands the connector carries (LC-duplex 2, MPO 8–24)."
            />
          )}
        </div>
      </FormSection>

      <FormSection title="State" card>
        <FormCheckbox
          label="Mark connected"
          checked={markConnected}
          onChange={(v) => {
            setMarkConnected(v)
            if (v) setReserved(false)
          }}
        />
        {!port?.cable && (
          <FormCheckbox
            label="Reserved"
            checked={reserved}
            onChange={(v) => {
              setReserved(v)
              if (v) setMarkConnected(false)
            }}
          />
        )}
        {reserved && !port?.cable && (
          <FormText
            label="Reservation note"
            value={reserveNote}
            onChange={setReserveNote}
            placeholder="Who or what this port is for"
          />
        )}
      </FormSection>

      <FormSection title="Notes" card>
        <FormText
          label="Description"
          value={description}
          onChange={setDescription}
          placeholder="Optional"
          error={fieldErrors.description}
        />
      </FormSection>

      <Field label="Tags" error={fieldErrors.tag_ids}>
        <TagMultiSelect
          options={tags.data?.results ?? []}
          value={tagIds}
          onChange={setTagIds}
        />
      </Field>
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create front port"}
      />
    </form>
  )
}
