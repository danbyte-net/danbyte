import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { FollowOptions, InventoryRun } from "@/lib/api"
import { DevicePicker } from "@/components/device-picker"
import { useDiscoveryStatus } from "@/components/discovery/status"
import {
  Field,
  FormCombobox,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { EmptyState } from "@/components/empty-state"
import { Loading } from "@/components/loading"
import { PrefixPicker } from "@/components/prefix-picker"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { useMe } from "@/lib/use-me"

/** Whether "Follow neighbours" is offered: Discovery is on, and the person
 * may run its profiles and poll devices. */
export function useCanFollow(): boolean {
  const { canDo } = useMe()
  const may = canDo("inventoryprofile", "scan") && canDo("device", "change")
  const status = useDiscoveryStatus(may)
  return may && !!status.data?.active
}

/** Follow neighbours from a device, or from the devices in a prefix (#581).
 * The run it starts is a Discovery run. */
export function FollowDialog({
  device,
  onClose,
}: {
  /** Start from this device; left out, the dialog asks. */
  device?: { id: string; name: string }
  onClose: () => void
}) {
  const options = useQuery({
    queryKey: ["discovery", "follow"],
    queryFn: () => api<FollowOptions>("/api/discovery/follow/"),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="md">
        <DialogHeader>
          <DialogTitle>
            {device
              ? `Follow neighbours from ${device.name}`
              : "Follow neighbours"}
          </DialogTitle>
        </DialogHeader>
        {options.isError ? (
          <QueryError error={options.error} />
        ) : !options.data ? (
          <Loading />
        ) : options.data.profiles.length === 0 ? (
          <EmptyState title="No profile allows following neighbours.">
            <Link to="/discovery" className="link" onClick={onClose}>
              Discovery profiles
            </Link>
          </EmptyState>
        ) : (
          <FollowForm
            device={device}
            options={options.data}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function FollowForm({
  device,
  options,
  onClose,
}: {
  device?: { id: string; name: string }
  options: FollowOptions
  onClose: () => void
}) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const usable = options.profiles.filter((p) => !p.reason)
  const [from, setFrom] = useState<"device" | "prefix">("device")
  const [deviceId, setDeviceId] = useState<string | null>(device?.id ?? null)
  const [prefixId, setPrefixId] = useState<string | null>(null)
  const [profile, setProfile] = useState<string | null>(
    usable.length === 1 ? usable[0].id : null
  )
  const [steps, setSteps] = useState(String(options.steps.default))
  const [limit, setLimit] = useState(String(options.limit.default))
  const start = useMutation({
    mutationFn: () =>
      api<InventoryRun>("/api/discovery/follow/", {
        method: "POST",
        body: JSON.stringify({
          profile,
          ...(from === "device"
            ? { devices: deviceId ? [deviceId] : [] }
            : { prefix: prefixId }),
          steps: Number(steps),
          limit: Number(limit),
        }),
      }),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ["discovery", "runs"] })
      onClose()
      void nav({ to: "/discovery/runs/$runId", params: { runId: run.id } })
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })
  return (
    <>
      <div className="grid gap-4">
        {!device && (
          <div className="grid gap-3">
            <Field label="Start from" group>
              <SegmentedTabs
                value={from}
                onValueChange={setFrom}
                items={[
                  { value: "device", label: "A device" },
                  { value: "prefix", label: "A prefix" },
                ]}
              />
            </Field>
            {from === "device" ? (
              <DevicePicker
                value={deviceId}
                onChange={setDeviceId}
                error={fieldErrors.devices}
              />
            ) : (
              <PrefixPicker
                value={prefixId}
                onChange={setPrefixId}
                error={fieldErrors.prefix || fieldErrors.devices}
              />
            )}
          </div>
        )}
        <FormCombobox
          label="Discovery profile"
          required
          info="Only addresses in the ranges this profile names are contacted: its prefixes, and those of its sites, regions and VRFs. Its authorisation and window apply."
          value={profile}
          onChange={setProfile}
          options={options.profiles.map((p) => ({
            value: p.id,
            label: p.name,
            hint: p.reason || undefined,
            disabled: !!p.reason,
          }))}
          placeholder="Select a profile…"
          searchPlaceholder="Search profiles…"
          emptyText="No profiles you may run."
          error={
            fieldErrors.profile || (device ? fieldErrors.devices : undefined)
          }
        />
        <div className="grid grid-cols-2 gap-3">
          <FormText
            label="Steps"
            type="number"
            min={1}
            max={options.steps.max}
            value={steps}
            onChange={setSteps}
            info="How far from the start: 1 reads the switches next to it."
            error={fieldErrors.steps}
          />
          <FormText
            label="At most"
            hint="devices"
            type="number"
            min={1}
            max={options.limit.max}
            value={limit}
            onChange={setLimit}
            error={fieldErrors.limit}
          />
        </div>
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onClose} disabled={start.isPending}>
          Cancel
        </Button>
        <Button
          writes="POST /api/discovery/follow/"
          onClick={() => start.mutate()}
          disabled={
            start.isPending ||
            !profile ||
            !(from === "device" ? deviceId : prefixId)
          }
        >
          {start.isPending ? "Starting…" : "Follow"}
        </Button>
      </DialogFooter>
    </>
  )
}
