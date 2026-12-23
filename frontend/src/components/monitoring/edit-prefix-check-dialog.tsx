import { useState } from "react"
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query"
import { X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { IPAddress, PrefixCheckAssignment, ScheduleMode } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  FormCheckbox,
  FormFooter,
  FormSelect,
  FormText,
} from "@/components/forms"
import { IpPicker } from "@/components/ip-picker"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SCHEDULE_LABELS } from "./prefix-checks"

const NUMBERS = [
  ["interval_seconds", "Interval in seconds"],
  ["rise", "Good results before up"],
  ["fall", "Bad results before down"],
] as const

/** How a check runs in one prefix. Its template stays as it is. */
export function EditPrefixCheckDialog({
  prefixId,
  tenantInterval,
  check,
  onClose,
}: {
  prefixId: string
  /** What a check that follows the tenant runs at. */
  tenantInterval: number
  check: PrefixCheckAssignment
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [enabled, setEnabled] = useState(check.enabled)
  const [children, setChildren] = useState(check.apply_to_children)
  const [schedule, setSchedule] = useState<ScheduleMode>(check.schedule_mode)
  const [numbers, setNumbers] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      NUMBERS.map(([k]) => [k, check.overrides[k]?.toString() ?? ""])
    )
  )
  const [excluded, setExcluded] = useState(check.exclusions)
  const names = useQueries({
    queries: excluded.map((id) => ({
      queryKey: ["ip", id],
      queryFn: () => api<IPAddress>(`/api/ips/${id}/`),
    })),
  })
  const save = useMutation({
    mutationFn: () => {
      const overrides = { ...check.overrides }
      for (const [k] of NUMBERS)
        if (numbers[k].trim()) overrides[k] = Number(numbers[k])
        else delete overrides[k]
      return api(`/api/monitoring/assignments/${check.id}/`, {
        method: "PATCH",
        body: JSON.stringify({
          enabled,
          apply_to_children: children,
          schedule_mode: schedule,
          overrides,
          exclusions: excluded,
        }),
      })
    },
    onSuccess: () => {
      toast.success("Saved")
      void qc.invalidateQueries({ queryKey: ["prefix-checks", prefixId] })
      void qc.invalidateQueries({ queryKey: ["monitored-addresses"] })
      onClose()
    },
    onError: (err) => apiErrorToast(err),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>{check.template.name}</DialogTitle>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <FormCheckbox
            label="Enabled"
            checked={enabled}
            onChange={setEnabled}
          />
          <FormCheckbox
            label="Also in child prefixes"
            checked={children}
            onChange={setChildren}
          />
          <FormSelect
            label="Schedule"
            value={schedule}
            onChange={(v) => v && setSchedule(v as ScheduleMode)}
            options={Object.entries(SCHEDULE_LABELS).map(([value, label]) => ({
              value,
              label,
            }))}
          />
          <div className="grid gap-3 sm:grid-cols-3">
            {NUMBERS.map(([k, label]) => (
              <FormText
                key={k}
                label={label}
                type="number"
                min={1}
                // Only a schedule of its own has an interval of its own.
                disabled={k === "interval_seconds" && schedule !== "custom_on"}
                value={
                  k === "interval_seconds" && schedule !== "custom_on"
                    ? schedule === "follow_global"
                      ? String(tenantInterval)
                      : ""
                    : numbers[k]
                }
                placeholder={String(check.template[k])}
                onChange={(v) => setNumbers((n) => ({ ...n, [k]: v }))}
              />
            ))}
          </div>
          <IpPicker
            label="Not on these addresses"
            value={null}
            onChange={(id) =>
              id && setExcluded((x) => (x.includes(id) ? x : [...x, id]))
            }
          />
          {excluded.length > 0 && (
            <ul className="max-h-40 divide-y divide-border overflow-auto rounded-md border border-border text-sm">
              {excluded.map((id, n) => (
                <li key={id} className="flex items-center gap-2 px-3 py-1">
                  <span className="font-mono">
                    {names[n].data?.ip_address ?? "…"}
                  </span>
                  <button
                    type="button"
                    aria-label={`Remove ${names[n].data?.ip_address ?? ""}`}
                    className="ml-auto text-muted-foreground hover:text-foreground"
                    onClick={() =>
                      setExcluded((x) => x.filter((i) => i !== id))
                    }
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <FormFooter
            onCancel={onClose}
            submitting={save.isPending}
            submitLabel="Save"
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}
