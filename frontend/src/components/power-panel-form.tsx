import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useSiteOptions } from "@/lib/use-site-options"
import { useDefaultSite } from "@/lib/use-working-site"
import { toast } from "sonner"

import { apiAll } from "@/lib/api-all"
import type {
  LocationOption,
  PowerPanel,
  PowerPanelWritePayload,
} from "@/lib/api"
import {
  FormCombobox,
  FormFooter,
  FormSection,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { DevicePicker } from "@/components/device-picker"
import { CustomFieldInputs } from "@/components/custom-field-inputs"
import { useSaveObject } from "@/lib/save-object"

export interface PowerPanelFormProps {
  panel?: PowerPanel
  onSaved: (v: PowerPanel) => void
  onCancel: () => void
}

export function PowerPanelForm({
  panel,
  onSaved,
  onCancel,
}: PowerPanelFormProps) {
  const isEdit = !!panel
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()

  const [name, setName] = useState(panel?.name ?? "")
  const [siteId, setSiteId] = useState<string | null>(panel?.site?.id ?? null)
  const [locationId, setLocationId] = useState<string | null>(
    panel?.location?.id ?? null
  )
  const [upsId, setUpsId] = useState<string | null>(panel?.ups?.id ?? null)
  const [comments, setComments] = useState(panel?.comments ?? "")
  const [tagIds, setTagIds] = useState<number[]>(
    panel?.tags.map((t) => t.id) ?? []
  )
  const [customFields, setCustomFields] = useState<Record<string, unknown>>(
    panel?.custom_fields ?? {}
  )

  useEffect(() => {
    if (!panel) return
    setName(panel.name)
    setSiteId(panel.site?.id ?? null)
    setLocationId(panel.location?.id ?? null)
    setUpsId(panel.ups?.id ?? null)
    setComments(panel.comments)
    setTagIds(panel.tags.map((t) => t.id))
    setCustomFields(panel.custom_fields ?? {})
    reset()
  }, [panel, reset])

  const sites = useSiteOptions()
  useDefaultSite(siteId, setSiteId, sites.options, isEdit)
  // Locations are per-site - the list follows the chosen site.
  const locations = useQuery({
    queryKey: ["locations-picker", siteId],
    queryFn: () =>
      apiAll<LocationOption>(`/api/locations/?picker=1&site=${siteId}`),
    enabled: !!siteId,
    staleTime: 5 * 60_000,
  })

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: PowerPanelWritePayload = {
        name: name.trim(),
        site_id: siteId ?? "",
        location_id: locationId,
        // Sent when changed: a UPS you may not view reads as none.
        ...(upsId !== (panel?.ups?.id ?? null) ? { ups_id: upsId } : {}),
        comments: comments.trim(),
        tag_ids: tagIds,
        custom_fields: customFields,
      }
      return saveObject<PowerPanel>({
        objectType: "api.powerpanel",
        endpoint: "/api/power-panels/",
        id: isEdit ? panel!.id : undefined,
        base: panel,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["power-panels"] })
      qc.invalidateQueries({ queryKey: ["power-panels-picker"] })
      qc.invalidateQueries({ queryKey: ["power-panel", saved.id] })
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
      className="@container grid gap-4"
    >
      <FormSection title="Power panel" card>
        <FormText
          label="Name"
          required
          autoFocus={!isEdit}
          value={name}
          onChange={setName}
          error={fieldErrors.name}
        />
        <FormCombobox
          label="Site"
          required
          value={siteId}
          onChange={(v) => {
            setSiteId(v)
            setLocationId(null) // locations are per-site
          }}
          options={sites.options.map((s) => ({
            value: s.id,
            label: s.name,
          }))}
          placeholder="Select site"
          searchPlaceholder="Search sites…"
          emptyText="No sites."
          error={fieldErrors.site_id}
        />
        <FormCombobox
          label="Location"
          hint="optional · within the site"
          value={locationId}
          onChange={setLocationId}
          options={(locations.data?.results ?? []).map((l) => ({
            value: l.id,
            label: l.name,
          }))}
          noneLabel="No location"
          placeholder={siteId ? "Select a location…" : "Pick a site first"}
          searchPlaceholder="Search locations…"
          emptyText="No locations in this site."
          disabled={!siteId}
          error={fieldErrors.location_id}
        />
        <DevicePicker
          label="Supplied from UPS"
          info="What hangs on this panel's feeds then counts in the load of the UPS."
          value={upsId}
          onChange={setUpsId}
          noneLabel="No UPS"
          error={fieldErrors.ups_id}
        />
      </FormSection>

      <FormSection title="Notes" card>
        <FormTextarea
          label="Comments"
          value={comments}
          onChange={setComments}
          error={fieldErrors.comments}
        />
      </FormSection>

      <FormTags
        label="Tags"
        value={tagIds}
        onChange={setTagIds}
        error={fieldErrors.tag_ids}
      />
      <CustomFieldInputs
        model="powerpanel"
        value={customFields}
        onChange={setCustomFields}
      />
      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create panel"}
      />
    </form>
  )
}
