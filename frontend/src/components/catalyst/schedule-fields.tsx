import type { CatalystConnection } from "@/lib/api"
import { FormCombobox, FormSelect, FormText } from "@/components/forms"
import { usePickerOptions } from "@/components/servicenow/use-picker-options"

export interface Schedule {
  sync_mode: CatalystConnection["sync_mode"]
  poll_interval_minutes: string
  grace_days: string
  vrf_id: string | null
  vrf_mode: CatalystConnection["vrf_mode"]
}

export const scheduleOf = (conn?: CatalystConnection): Schedule => ({
  sync_mode: conn?.sync_mode ?? "review",
  poll_interval_minutes: String(conn?.poll_interval_minutes ?? 360),
  grace_days: String(conn?.grace_days ?? 7),
  vrf_id: conn?.vrf_id ?? null,
  vrf_mode: conn?.vrf_mode ?? "pinned",
})

export const scheduleBody = (s: Schedule) => ({
  ...s,
  poll_interval_minutes: Number(s.poll_interval_minutes) || 360,
  grace_days: Number(s.grace_days) || 0,
})

/** When the import runs and where its addresses go. */
export function ScheduleFields({
  value: v,
  onChange,
  errors,
}: {
  value: Schedule
  onChange: (v: Schedule) => void
  errors: Record<string, string | undefined>
}) {
  const vrfs = usePickerOptions("vrfs-picker", "/api/vrfs/?picker=1")
  const set = (patch: Partial<Schedule>) => onChange({ ...v, ...patch })
  return (
    <div className="grid max-w-3xl gap-3 sm:grid-cols-3">
      <FormSelect
        label="Mode"
        value={v.sync_mode}
        onChange={(m) =>
          set({ sync_mode: m === "auto" || m === "manual" ? m : "review" })
        }
        options={[
          { value: "review", label: "Review" },
          { value: "auto", label: "Automatic" },
          { value: "manual", label: "Manual" },
        ]}
        info="Review: each run proposes changes for a person to accept. Automatic: clear changes apply by themselves; unclear ones still wait. Manual: runs only on Sync now."
        error={errors.sync_mode}
      />
      <FormText
        label="Interval in minutes"
        type="number"
        value={v.poll_interval_minutes}
        onChange={(x) => set({ poll_interval_minutes: x })}
        disabled={v.sync_mode === "manual"}
        error={errors.poll_interval_minutes}
      />
      <FormText
        label="Missing after days"
        type="number"
        value={v.grace_days}
        onChange={(x) => set({ grace_days: x })}
        info="A linked device gone from Catalyst Center this long is flagged as missing. It is never deleted."
        error={errors.grace_days}
      />
      <FormCombobox
        label="Address VRF"
        value={v.vrf_id}
        onChange={(x) => set({ vrf_id: x })}
        noneLabel="Global"
        placeholder="Global"
        options={vrfs}
        error={errors.vrf_id}
      />
      <FormSelect
        label="Address outside it"
        value={v.vrf_mode}
        onChange={(x) =>
          set({ vrf_mode: x === "search" ? "search" : "pinned" })
        }
        options={[
          { value: "pinned", label: "Skip" },
          { value: "search", label: "Look in other VRFs" },
        ]}
        info="What to do with a management address that has no prefix in the VRF."
        error={errors.vrf_mode}
      />
    </div>
  )
}
