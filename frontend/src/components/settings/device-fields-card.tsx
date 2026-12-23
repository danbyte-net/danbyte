import { useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { DeviceFieldVisibility } from "@/lib/api"
import { FormCheckbox } from "@/components/forms"
import { LevelCard, useMirrored } from "@/components/settings/levels"
import type { LevelStore } from "@/components/settings/levels"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"

type Fields = DeviceFieldVisibility & Record<string, unknown>
interface Mirrored extends Record<string, unknown> {
  device_field_visibility: Fields
}

const FIELDS: {
  key: keyof DeviceFieldVisibility
  label: string
  hint?: string
}[] = [
  { key: "comments", label: "Comments" },
  { key: "location", label: "Location", hint: "Location inside the site" },
  { key: "cluster", label: "Cluster", hint: "Cluster the device belongs to" },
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

const URL = "/api/deployment/device-fields/"

/** Which optional fields devices have. */
export function DeviceFieldsCard() {
  const qc = useQueryClient()
  const held = useSettingsScopes()
  const all = useQuery({
    queryKey: ["deployment-device-fields"],
    queryFn: () => api<Fields>(URL),
    enabled: held.deployment,
  })
  const { tenant } = useMirrored<Mirrored>("override_device_fields", [
    "device_field_visibility",
  ])
  const stores: Record<"deployment" | "tenant", LevelStore<Fields>> = {
    deployment: {
      data: all.data,
      error: all.error,
      save: async (patch) => {
        const data = await api<Fields>(URL, {
          method: "PUT",
          body: JSON.stringify(patch),
        })
        qc.setQueryData(["deployment-device-fields"], data)
        for (const key of ["tenant-settings", "device-field-visibility"])
          void qc.invalidateQueries({ queryKey: [key] })
      },
    },
    tenant: {
      data: tenant.data?.device_field_visibility,
      error: tenant.error,
      own: tenant.own,
      defaults: tenant.defaults?.device_field_visibility,
      // One value on the server: the changed ticks go with the others.
      save: (patch, own) =>
        tenant.save(
          Object.keys(patch).length
            ? {
                device_field_visibility: {
                  ...(tenant.data?.device_field_visibility as Fields),
                  ...patch,
                },
              }
            : {},
          own
        ),
    },
  }
  return (
    <LevelCard<Fields>
      title="Device fields"
      description="Fields on the device page and in the device form. A hidden field keeps its values."
      group="device_fields"
      stores={stores}
    >
      {(f) =>
        FIELDS.map(({ key, label, hint }) => (
          <FormCheckbox
            key={key}
            label={label}
            hint={hint}
            checked={f.value[key]}
            onChange={(v) => f.set(key, v)}
          />
        ))
      }
    </LevelCard>
  )
}
