import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import {
  type PowerFeed,
  type PowerFeedType,
  type PowerFeedWritePayload,
  type PowerPanelOption,
  type PowerPhase,
  type PowerSide,
  type PowerSupply,
  type RackOption,
  type Status,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  FormColumn,
  FormColumns,
  FormCombobox,
  FormFooter,
  FormSection,
  FormSelect,
  FormStatusSelect,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { useSaveObject } from "@/lib/save-object"

const TYPES: { value: PowerFeedType; label: string }[] = [
  { value: "primary", label: "Primary" },
  { value: "redundant", label: "Redundant" },
]
const SUPPLIES: { value: PowerSupply; label: string }[] = [
  { value: "ac", label: "AC" },
  { value: "dc", label: "DC" },
]
const SIDES = [
  { value: "A", label: "A" },
  { value: "B", label: "B" },
]
const PHASES: { value: PowerPhase; label: string }[] = [
  { value: "single", label: "Single phase" },
  { value: "three", label: "Three phase" },
]

export interface PowerFeedFormProps {
  feed?: PowerFeed
  onSaved: (v: PowerFeed) => void
  onCancel: () => void
}

export function PowerFeedForm({ feed, onSaved, onCancel }: PowerFeedFormProps) {
  const isEdit = !!feed
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()

  const [name, setName] = useState(feed?.name ?? "")
  const [panelId, setPanelId] = useState<string | null>(
    feed?.power_panel?.id ?? null
  )
  const [rackId, setRackId] = useState<string | null>(feed?.rack?.id ?? null)
  const [statusId, setStatusId] = useState<string | null>(
    feed?.status?.id ?? null
  )
  const [type, setType] = useState<PowerFeedType>(feed?.type ?? "primary")
  const [supply, setSupply] = useState<PowerSupply>(feed?.supply ?? "ac")
  const [phase, setPhase] = useState<PowerPhase>(feed?.phase ?? "single")
  const [side, setSide] = useState<PowerSide>(feed?.side ?? "")
  const [voltage, setVoltage] = useState(
    feed?.voltage != null ? String(feed.voltage) : ""
  )
  const [amperage, setAmperage] = useState(
    feed?.amperage != null ? String(feed.amperage) : ""
  )
  const [maxUtil, setMaxUtil] = useState(
    feed?.max_utilization != null ? String(feed.max_utilization) : "80"
  )
  const [comments, setComments] = useState(feed?.comments ?? "")
  const [tagIds, setTagIds] = useState<number[]>(
    feed?.tags.map((t) => t.id) ?? []
  )
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    feed?.custom_fields ?? {}
  )

  useEffect(() => {
    if (!feed) return
    setName(feed.name)
    setPanelId(feed.power_panel?.id ?? null)
    setRackId(feed.rack?.id ?? null)
    setStatusId(feed.status?.id ?? null)
    setType(feed.type)
    setSupply(feed.supply)
    setPhase(feed.phase)
    setSide(feed.side)
    setVoltage(feed.voltage != null ? String(feed.voltage) : "")
    setAmperage(feed.amperage != null ? String(feed.amperage) : "")
    setMaxUtil(
      feed.max_utilization != null ? String(feed.max_utilization) : "80"
    )
    setComments(feed.comments)
    setTagIds(feed.tags.map((t) => t.id))
    setCustomFields(feed.custom_fields ?? {})
    reset()
  }, [feed, reset])

  const panels = useQuery({
    queryKey: ["power-panels-picker"],
    queryFn: () => apiAll<PowerPanelOption>("/api/power-panels/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const racks = useQuery({
    queryKey: ["racks-picker"],
    queryFn: () => apiAll<RackOption>("/api/racks/?picker=1"),
    staleTime: 10 * 60_000,
  })
  const statuses = useQuery({
    queryKey: ["statuses", "powerfeed"],
    queryFn: () =>
      apiAll<Status>("/api/statuses/?available_to=powerfeed&picker=1"),
    staleTime: 5 * 60_000,
  })

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: PowerFeedWritePayload = {
        name: name.trim(),
        power_panel_id: panelId ?? "",
        rack_id: rackId,
        status_id: statusId,
        type,
        supply,
        phase,
        side,
        voltage: voltage ? Number(voltage) : null,
        amperage: amperage ? Number(amperage) : null,
        max_utilization: maxUtil ? Number(maxUtil) : 80,
        comments: comments.trim(),
        tag_ids: tagIds,
        custom_fields: customFields,
      }
      return saveObject<PowerFeed>({
        objectType: "api.powerfeed",
        endpoint: "/api/power-feeds/",
        id: isEdit ? feed!.id : undefined,
        base: feed,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["power-feeds"] })
      qc.invalidateQueries({ queryKey: ["embedded-power-feeds"] })
      qc.invalidateQueries({ queryKey: ["power-feed", saved.id] })
      qc.invalidateQueries({ queryKey: ["power-panels"] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        mutation.mutate()
      }}
      className="grid gap-4"
    >
      <FormColumns>
        <FormColumn>
          <FormSection title="Power feed" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Name"
                required
                autoFocus={!isEdit}
                value={name}
                onChange={setName}
                error={fieldErrors.name}
              />
              <FormStatusSelect
                value={statusId}
                onChange={setStatusId}
                options={statuses.data?.results ?? []}
                noneLabel="No status"
                placeholder="Select a status…"
                error={fieldErrors.status_id}
              />
            </div>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormCombobox
                label="Power panel"
                required
                value={panelId}
                onChange={setPanelId}
                options={(panels.data?.results ?? []).map((p) => ({
                  value: p.id,
                  label: p.name,
                }))}
                placeholder="Select panel"
                searchPlaceholder="Search panels…"
                emptyText="No panels."
                error={fieldErrors.power_panel_id}
              />
              <FormCombobox
                label="Rack"
                hint="optional"
                value={rackId}
                onChange={setRackId}
                options={(racks.data?.results ?? []).map((r) => ({
                  value: r.id,
                  label: r.name,
                }))}
                noneLabel="No rack"
                placeholder="No rack"
                searchPlaceholder="Search racks…"
                emptyText="No racks."
                error={fieldErrors.rack_id}
              />
            </div>
          </FormSection>

          <FormSection title="Notes" card>
            <FormTextarea
              label="Comments"
              value={comments}
              onChange={setComments}
              error={fieldErrors.comments}
            />
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Electrical" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormSelect
                label="Type"
                value={type}
                onChange={(v) => setType((v as PowerFeedType) ?? "primary")}
                options={TYPES}
              />
              <FormSelect
                label="Supply"
                value={supply}
                onChange={(v) => setSupply((v as PowerSupply) ?? "ac")}
                options={SUPPLIES}
              />
              <FormSelect
                label="Phase"
                value={phase}
                onChange={(v) => setPhase((v as PowerPhase) ?? "single")}
                options={PHASES}
              />
              <FormSelect
                label="Side"
                value={side || null}
                onChange={(v) => setSide((v as PowerSide | null) ?? "")}
                options={SIDES}
                noneLabel="Not recorded"
              />
            </div>
            <div className="grid gap-3 @md:grid-cols-3">
              <FormText
                label="Voltage (V)"
                type="number"
                value={voltage}
                onChange={setVoltage}
                error={fieldErrors.voltage}
              />
              <FormText
                label="Amperage (A)"
                type="number"
                value={amperage}
                onChange={setAmperage}
                error={fieldErrors.amperage}
              />
              <FormText
                label="Max utilization (%)"
                type="number"
                value={maxUtil}
                onChange={setMaxUtil}
                error={fieldErrors.max_utilization}
              />
            </div>
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />
      <CustomFieldInputs
        model="powerfeed"
        value={customFields}
        onChange={setCustomFields}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create feed"}
      />
    </form>
  )
}
