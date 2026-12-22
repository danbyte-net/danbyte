import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { BusinessHours } from "@/lib/api"
import { BusinessHoursField } from "@/components/business-hours-field"
import { useFieldErrors } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"

const ENDPOINT = "/api/me/working-hours/"

interface Hours {
  hours: BusinessHours
  tz: string
}

/** The hours you say you work, shown on your page. */
export function WorkingHoursCard() {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ["my-working-hours"],
    queryFn: () => api<Hours>(ENDPOINT),
  })
  const [form, setForm] = useState<Hours | null>(null)
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  useEffect(() => {
    if (data) setForm(data)
  }, [data])
  const save = useMutation({
    mutationFn: (v: Hours) =>
      api<Hours>(ENDPOINT, {
        method: "PUT",
        body: JSON.stringify(v),
      }),
    onSuccess: (saved) => {
      reset()
      qc.setQueryData(["my-working-hours"], saved)
      void qc.invalidateQueries({ queryKey: ["person"] })
      toast.success("Saved")
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  if (!data || !form) return null
  const change = (hours: BusinessHours) =>
    setForm({
      hours,
      // The zone this browser is in, until another is chosen.
      tz: form.tz || Intl.DateTimeFormat().resolvedOptions().timeZone || "",
    })
  return (
    <SettingsCard
      title="Working hours"
      description="Shown on your page, and on the contact linked to you."
      onSave={() => save.mutate(form)}
      dirty={
        JSON.stringify(form.hours) !== JSON.stringify(data.hours) ||
        form.tz !== data.tz
      }
      saving={save.isPending}
    >
      <BusinessHoursField
        label="Hours"
        value={form.hours}
        tz={form.tz}
        onChange={change}
        onTzChange={(tz) => setForm({ ...form, tz })}
        error={fieldErrors.hours || fieldErrors.tz}
      />
    </SettingsCard>
  )
}
