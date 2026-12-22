import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { BusinessHours } from "@/lib/api"
import { joinNights, splitNights } from "@/lib/nights"
import { BusinessHoursField } from "@/components/business-hours-field"
import { useFieldErrors } from "@/components/forms"
import { SettingsCard } from "@/components/settings/settings-card"

const ENDPOINT = "/api/me/working-hours/"

interface Hours {
  hours: BusinessHours
  tz: string
}

/** The hours you say you work, shown on your page. A night shift ends the day
 * after ("22:00 to 06:00"); it is stored as the two days it is. */
export function WorkingHoursCard() {
  const qc = useQueryClient()
  const { data } = useQuery({
    queryKey: ["my-working-hours"],
    queryFn: () => api<Hours>(ENDPOINT),
  })
  const [form, setForm] = useState<Hours | null>(null)
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  useEffect(() => {
    if (data) setForm({ hours: joinNights(data.hours), tz: data.tz })
  }, [data])
  const save = useMutation({
    mutationFn: (v: Hours) =>
      api<Hours>(ENDPOINT, {
        method: "PUT",
        body: JSON.stringify({ hours: splitNights(v.hours), tz: v.tz }),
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
        JSON.stringify(splitNights(form.hours)) !==
          JSON.stringify(data.hours) || form.tz !== data.tz
      }
      saving={save.isPending}
    >
      <WorkingHoursField
        value={form}
        onChange={change}
        onTzChange={(tz) => setForm({ ...form, tz })}
        error={fieldErrors.hours || fieldErrors.tz}
      />
    </SettingsCard>
  )
}

/** The one place the hours are typed in: the field contacts use, until the
 * shared time picker replaces what is in it. */
function WorkingHoursField({
  value,
  onChange,
  onTzChange,
  error,
}: {
  value: Hours
  onChange: (hours: BusinessHours) => void
  onTzChange: (tz: string) => void
  error?: string
}) {
  return (
    <BusinessHoursField
      label="Hours"
      value={value.hours}
      tz={value.tz}
      onChange={onChange}
      onTzChange={onTzChange}
      error={error}
    />
  )
}
