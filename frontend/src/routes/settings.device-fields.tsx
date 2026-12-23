import { createFileRoute } from "@tanstack/react-router"
import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api, type DeviceFieldVisibility } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import { FormCheckbox } from "@/components/forms"
import { Loading } from "@/components/loading"
import {
  SettingsCard,
  SettingsGrid,
  SettingsHeader,
} from "@/components/settings/settings-card"

export const Route = createFileRoute("/settings/device-fields")({
  component: DeviceFieldsPage,
})

const DEVICE_FIELDS: {
  key: keyof DeviceFieldVisibility
  label: string
  hint?: string
}[] = [
  { key: "comments", label: "Comments" },
  {
    key: "location",
    label: "Location",
    hint: "Location inside the site",
  },
  {
    key: "cluster",
    label: "Cluster",
    hint: "Cluster the device belongs to",
  },
  {
    key: "airflow",
    label: "Airflow",
    hint: "Front to back, back to front, and so on",
  },
  {
    key: "cooling_method",
    label: "Cooling method",
    hint: "If it differs from the device type",
  },
  { key: "latitude", label: "Latitude", hint: "For the site map" },
  { key: "longitude", label: "Longitude", hint: "For the site map" },
]

function DeviceFieldsPage() {
  const { canManageDeployment, isLoading } = useMe()
  if (isLoading) return <Loading />
  if (!canManageDeployment) {
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )
  }
  return (
    <div className="space-y-6">
      <SettingsHeader title="Device fields" />
      <SettingsGrid>
        <DeviceFieldsCard />
      </SettingsGrid>
    </div>
  )
}

function DeviceFieldsCard() {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ["device-field-visibility"],
    queryFn: () => api<DeviceFieldVisibility>("/api/deployment/device-fields/"),
  })
  const [fields, setFields] = useState<DeviceFieldVisibility | null>(null)
  useEffect(() => {
    if (data) setFields(data)
  }, [data])

  const save = useMutation({
    mutationFn: () =>
      api<DeviceFieldVisibility>("/api/deployment/device-fields/", {
        method: "PUT",
        body: JSON.stringify(fields),
      }),
    onSuccess: (d) => {
      qc.setQueryData(["device-field-visibility"], d)
      qc.invalidateQueries({ queryKey: ["device-field-visibility"] })
      toast.success("Saved device fields")
    },
    onError: (e) => apiErrorToast(e),
  })

  if (!fields) return null
  return (
    <SettingsCard
      title="Device fields"
      description="Fields on the device page and in the device form. A hidden field keeps its values."
      onSave={() => save.mutate()}
      dirty={JSON.stringify(fields) !== JSON.stringify(data)}
      saving={save.isPending}
    >
      {DEVICE_FIELDS.map((f) => (
        <FormCheckbox
          key={f.key}
          label={f.label}
          checked={fields[f.key]}
          onChange={(v) => setFields({ ...fields, [f.key]: v })}
          hint={f.hint}
        />
      ))}
    </SettingsCard>
  )
}
