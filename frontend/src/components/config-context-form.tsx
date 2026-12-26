import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { type ConfigContext, type ConfigContextWritePayload } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  CheckList,
  Field,
  FormCheckbox,
  FormFooter,
  FormSection,
  FormText,
  FormTags,
  FormTextarea,
  useFieldErrors,
  type CheckOption,
} from "@/components/forms"
import { useSaveObject } from "@/lib/save-object"
import { parseJsonObject } from "@/lib/json-object"

interface NamedRow {
  id: string
  name: string
}

function usePicker(key: string, url: string) {
  return useQuery({
    queryKey: [key],
    queryFn: () => apiAll<NamedRow>(url),
    staleTime: 10 * 60_000,
  })
}

export interface ConfigContextFormProps {
  context?: ConfigContext
  onSaved: (v: ConfigContext) => void
  onCancel: () => void
}

export function ConfigContextForm({
  context,
  onSaved,
  onCancel,
}: ConfigContextFormProps) {
  const isEdit = !!context
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const saveObject = useSaveObject()

  const [name, setName] = useState(context?.name ?? "")
  const [weight, setWeight] = useState(
    context?.weight != null ? String(context.weight) : "1000"
  )
  const [isActive, setIsActive] = useState(context?.is_active ?? true)
  const [description, setDescription] = useState(context?.description ?? "")
  const [dataText, setDataText] = useState(
    context?.data ? JSON.stringify(context.data, null, 2) : "{}"
  )
  const [jsonError, setJsonError] = useState<string | null>(null)
  const [weightError, setWeightError] = useState<string | null>(null)
  const [regionIds, setRegionIds] = useState<string[]>(
    context?.regions.map((r) => r.id) ?? []
  )
  const [siteIds, setSiteIds] = useState<string[]>(
    context?.sites.map((s) => s.id) ?? []
  )
  const [roleIds, setRoleIds] = useState<string[]>(
    context?.device_roles.map((r) => r.id) ?? []
  )
  const [platformIds, setPlatformIds] = useState<string[]>(
    context?.platforms.map((p) => p.id) ?? []
  )
  const [tagIds, setTagIds] = useState<number[]>(
    context?.tags.map((t) => t.id) ?? []
  )

  useEffect(() => {
    if (!context) return
    setName(context.name)
    setWeight(String(context.weight))
    setIsActive(context.is_active)
    setDescription(context.description)
    setDataText(JSON.stringify(context.data ?? {}, null, 2))
    setWeightError(null)
    setRegionIds(context.regions.map((r) => r.id))
    setSiteIds(context.sites.map((s) => s.id))
    setRoleIds(context.device_roles.map((r) => r.id))
    setPlatformIds(context.platforms.map((p) => p.id))
    setTagIds(context.tags.map((t) => t.id))
    reset()
  }, [context, reset])

  const regions = usePicker("regions-picker", "/api/regions/?picker=1")
  const sites = usePicker("sites-picker", "/api/sites/?picker=1")
  const roles = usePicker("device-roles-picker", "/api/device-roles/?picker=1")
  const platforms = usePicker("platforms-picker", "/api/platforms/?picker=1")

  const opt = (rows?: NamedRow[]): CheckOption<string>[] =>
    (rows ?? []).map((r) => ({ value: r.id, label: r.name }))

  const mutation = useMutation({
    mutationFn: async () => {
      const parsed = parseJsonObject(dataText)
      if (parsed === undefined) {
        setJsonError("Data must be a valid JSON object.")
        throw new Error("Invalid JSON in data.")
      }
      const data = parsed ?? {}
      setJsonError(null)
      // Number("abc") is NaN, which would serialize as null and silently
      // clobber the weight - validate before building the payload.
      const trimmedWeight = weight.trim()
      const weightNum = trimmedWeight === "" ? 1000 : Number(trimmedWeight)
      if (!Number.isFinite(weightNum)) {
        setWeightError("Weight must be a number.")
        throw new Error("Invalid weight.")
      }
      setWeightError(null)
      const payload: ConfigContextWritePayload = {
        name: name.trim(),
        weight: weightNum,
        is_active: isActive,
        description: description.trim(),
        data,
        region_ids: regionIds,
        site_ids: siteIds,
        device_role_ids: roleIds,
        platform_ids: platformIds,
        tag_ids: tagIds,
      }
      return saveObject<ConfigContext>({
        objectType: "api.configcontext",
        endpoint: "/api/config-contexts/",
        id: isEdit ? context!.id : undefined,
        base: context,
        payload,
      })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["config-contexts"] })
      qc.invalidateQueries({ queryKey: ["config-context", saved.id] })
      toast.success(isEdit ? `Updated ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      const message = (err as Error).message
      if (message === "Invalid JSON in data." || message === "Invalid weight.")
        return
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
      <FormSection title="Context" card>
        <div className="grid gap-3 @md:grid-cols-2">
          <FormText
            label="Name"
            required
            autoFocus={!isEdit}
            value={name}
            onChange={setName}
            error={fieldErrors.name}
          />
          <FormText
            label="Weight"
            type="number"
            hint="higher wins"
            value={weight}
            onChange={(v) => {
              setWeight(v)
              setWeightError(null)
            }}
            error={weightError ?? fieldErrors.weight}
          />
        </div>
        <FormCheckbox
          label="Active"
          checked={isActive}
          onChange={setIsActive}
        />
        <FormTextarea
          label="Description"
          value={description}
          onChange={setDescription}
          error={fieldErrors.description}
        />
      </FormSection>

      <FormSection title="Data" card>
        <FormTextarea
          label="Data (JSON)"
          hint="Merged onto matching devices/VMs"
          rows={8}
          value={dataText}
          onChange={(v) => {
            setDataText(v)
            setJsonError(null)
          }}
          error={jsonError ?? fieldErrors.data}
        />
      </FormSection>

      <FormSection title="Assignment" card>
        <p className="text-[11px] text-muted-foreground">
          A context applies to a device/VM that matches{" "}
          <span className="font-medium">all</span> the dimensions set here.
          Leave a dimension empty to match everything.
        </p>
        <div className="grid gap-3 @md:grid-cols-2">
          <Field label="Regions">
            <CheckList
              options={opt(regions.data?.results)}
              value={regionIds}
              onChange={setRegionIds}
              empty="No regions."
            />
          </Field>
          <Field label="Sites">
            <CheckList
              options={opt(sites.data?.results)}
              value={siteIds}
              onChange={setSiteIds}
              empty="No sites."
            />
          </Field>
          <Field label="Device roles">
            <CheckList
              options={opt(roles.data?.results)}
              value={roleIds}
              onChange={setRoleIds}
              empty="No roles."
            />
          </Field>
          <Field label="Platforms">
            <CheckList
              options={opt(platforms.data?.results)}
              value={platformIds}
              onChange={setPlatformIds}
              empty="No platforms."
            />
          </Field>
          <FormTags
            label="Tags"
            info="Matches a device or VM carrying any of these tags."
            tenantOnly
            value={tagIds}
            onChange={setTagIds}
            error={fieldErrors.tag_ids}
          />
        </div>
      </FormSection>

      <FormFooter
        onCancel={onCancel}
        submitting={mutation.isPending}
        submitLabel={isEdit ? "Save changes" : "Create context"}
      />
    </form>
  )
}
