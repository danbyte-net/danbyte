import { useEffect, useId, useState } from "react"
import type { ReactNode } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  AvailabilityFrame,
  MonitoringSettings,
  VRFOption,
} from "@/lib/api"
import { Input } from "@/components/ui/input"
import { FormText } from "@/components/forms/text"
import { FormCombobox } from "@/components/forms/combobox"
import { FormSelect } from "@/components/forms/select"
import { FRAME_LABEL } from "@/components/monitoring/sla-status"
import { Checkbox } from "@/components/ui/checkbox"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { DevicePicker } from "@/components/device-picker"
import { Loading } from "@/components/loading"
import { InfoTip } from "@/components/ui/info-tip"
import { SettingsCard } from "@/components/settings/settings-card"
import { QueryError } from "@/components/query-error"
import { HostDiscoverySettings } from "@/components/discovery/host-discovery-settings"
import { INTERVALS } from "./check-fields"
import { changedOnly } from "@/lib/changed-only"
import { apiErrorToast } from "@/lib/api-toast"
import { cn } from "@/lib/utils"

// Named cadence options (minutes) for the discovery interval picker.
const MINUTE_INTERVALS = [
  { value: "5", label: "5 minutes" },
  { value: "15", label: "15 minutes" },
  { value: "30", label: "30 minutes" },
  { value: "60", label: "Hourly" },
  { value: "360", label: "6 hours" },
  { value: "720", label: "12 hours" },
  { value: "1440", label: "Daily" },
]

interface IpStatus {
  id: string
  name: string
  color: string
  text_color: string
  available_to: string[]
}

type Edits = Partial<MonitoringSettings>

/**
 * A card of this tenant's monitoring settings: it edits and saves its own
 * fields, and sends those that changed.
 */
function MonitoringCard({
  title,
  description,
  fields,
  children,
}: {
  title: string
  description?: ReactNode
  fields: readonly (keyof MonitoringSettings)[]
  children: (form: {
    draft: MonitoringSettings
    saved: MonitoringSettings
    set: <TKey extends keyof MonitoringSettings>(
      key: TKey,
      value: MonitoringSettings[TKey]
    ) => void
    patch: (edit: (now: MonitoringSettings) => Edits) => void
  }) => ReactNode
}) {
  const qc = useQueryClient()
  const { data: saved, error } = useQuery({
    queryKey: ["monitoring-settings"],
    queryFn: () => api<MonitoringSettings>("/api/monitoring/settings/"),
  })
  const [edits, setEdits] = useState<Edits>({})
  const save = useMutation({
    mutationFn: (body: Edits) =>
      api<MonitoringSettings>("/api/monitoring/settings/", {
        method: "PATCH",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["monitoring-settings"], data)
      setEdits({})
      void qc.invalidateQueries({ queryKey: ["monitoring-stats"] })
      // The MAC lists apply the MAC tracking settings when served (#305).
      for (const queryKey of [
        ["device-macs"],
        ["interface-macs"],
        ["mac"],
        ["mac-sightings"],
      ])
        void qc.invalidateQueries({ queryKey })
      toast.success("Saved")
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!saved)
    return (
      <SettingsCard title={title} description={description}>
        {error ? <QueryError error={error} /> : <Loading />}
      </SettingsCard>
    )
  const draft = { ...saved, ...edits }
  const changed = changedOnly(
    Object.fromEntries(fields.map((k) => [k, draft[k]])),
    saved
  ) as Edits
  const { snmp_default_vrf: vrf, ...body } = changed
  return (
    <SettingsCard
      title={title}
      description={description}
      dirty={Object.keys(changed).length > 0}
      saving={save.isPending}
      onSave={() =>
        save.mutate({
          ...body,
          // Read as an object, written as its id.
          ...(vrf === undefined
            ? {}
            : { snmp_default_vrf_id: vrf?.id ?? null }),
        })
      }
    >
      <div className="space-y-3">
        {children({
          draft,
          saved,
          set: (key, value) => setEdits((e) => ({ ...e, [key]: value })),
          patch: (edit) =>
            setEdits((e) => ({ ...e, ...edit({ ...saved, ...e }) })),
        })}
      </div>
    </SettingsCard>
  )
}

/** The statuses an IP address can have, and those already ticked, so that
 * they can be unticked. */
function StatusChecks({
  value,
  onChange,
}: {
  value: string[]
  onChange: (ids: string[]) => void
}) {
  const { data } = useQuery({
    queryKey: ["statuses-all"],
    queryFn: () => apiAll<IpStatus>("/api/statuses/"),
    staleTime: 5 * 60_000,
  })
  const statuses = (data?.results ?? []).filter(
    (s) => s.available_to.includes("ipaddress") || value.includes(s.id)
  )
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1.5">
      {statuses.map((s) => (
        <label key={s.id} className="flex items-center gap-2 text-[13px]">
          <Checkbox
            checked={value.includes(s.id)}
            onCheckedChange={() =>
              onChange(
                value.includes(s.id)
                  ? value.filter((x) => x !== s.id)
                  : [...value, s.id]
              )
            }
          />
          <span>{s.name}</span>
        </label>
      ))}
      {data && statuses.length === 0 && (
        <span className="text-[13px] text-muted-foreground">
          No IP statuses defined yet.
        </span>
      )}
    </div>
  )
}

export function ScheduleCard() {
  return (
    <MonitoringCard
      title="Schedule"
      fields={[
        "global_enabled",
        "default_interval_seconds",
        "stale_after_scans",
        "stale_after_days",
        "engine_offline_after_minutes",
        "fast_lane_max_checks",
        "availability_frame",
      ]}
    >
      {({ draft, set }) => (
        <>
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.global_enabled}
              onCheckedChange={(v) => set("global_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Run checks</span>
              <span className="text-[11px] text-muted-foreground">
                Off stops all checks that use the global schedule.
              </span>
            </span>
          </label>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <IntervalSelect
              label="Default check interval"
              hint="For new checks."
              value={draft.default_interval_seconds}
              onChange={(v) => set("default_interval_seconds", v)}
            />
            <NumberField
              label="Stale after failed checks"
              hint="An address that is down this many checks in a row is marked stale. 0 = never."
              value={draft.stale_after_scans}
              onChange={(v) => set("stale_after_scans", v)}
            />
            <NumberField
              label="Stale after days down"
              hint="0 = never."
              value={draft.stale_after_days}
              onChange={(v) => set("stale_after_days", v)}
            />
            <NumberField
              label="Outpost offline after"
              unit="minutes"
              hint="Sends an alert if an Outpost is silent this long. 0 = three times its poll interval."
              value={draft.engine_offline_after_minutes}
              onChange={(v) => set("engine_offline_after_minutes", v)}
            />
            <NumberField
              label="Checks under a minute"
              info="How many checks can run more often than once a minute. Other checks run at their normal interval. 0 = none."
              value={draft.fast_lane_max_checks}
              onChange={(v) => set("fast_lane_max_checks", v)}
            />
            <FormSelect
              label="Availability period"
              hint="Used in the Availability column of lists."
              value={draft.availability_frame}
              onChange={(v: string | null) =>
                v && set("availability_frame", v as AvailabilityFrame)
              }
              options={Object.entries(FRAME_LABEL).map(([value, label]) => ({
                value,
                label,
              }))}
            />
          </div>
        </>
      )}
    </MonitoringCard>
  )
}

export function SkipStatusesCard() {
  return (
    <MonitoringCard
      title="Do not check IP addresses with this status"
      description={
        <>
          They are shown as <span className="font-medium">Skipped</span>.
        </>
      }
      fields={["skip_ip_statuses"]}
    >
      {({ draft, set }) => (
        <>
          <StatusChecks
            value={draft.skip_ip_statuses}
            onChange={(v) => set("skip_ip_statuses", v)}
          />
        </>
      )}
    </MonitoringCard>
  )
}

export function ReverseDnsCard() {
  return (
    <MonitoringCard
      title="Reverse DNS"
      fields={[
        "dns_sync_enabled",
        "dns_clear_on_missing",
        "dns_preserve_if_alive",
        "dns_resolvers",
      ]}
    >
      {({ draft, set }) => (
        <>
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.dns_sync_enabled}
              onCheckedChange={(v) => set("dns_sync_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">
                Get DNS names from reverse DNS
              </span>
              <span className="text-[11px] text-muted-foreground">
                Saves the PTR record of each monitored IP address as its DNS
                name.
              </span>
            </span>
          </label>
          {draft.dns_sync_enabled && (
            <div className="ml-6 space-y-2">
              <label className="flex items-start gap-2">
                <Checkbox
                  checked={draft.dns_preserve_if_alive}
                  onCheckedChange={(v) => set("dns_preserve_if_alive", !!v)}
                  className="mt-0.5"
                />
                <span className="text-[13px]">
                  If the lookup fails and the address is up, keep the name
                </span>
              </label>
              <label className="flex items-start gap-2">
                <Checkbox
                  checked={draft.dns_clear_on_missing}
                  onCheckedChange={(v) => set("dns_clear_on_missing", !!v)}
                  className="mt-0.5"
                />
                <span className="text-[13px]">
                  If there is no PTR record, clear the name
                </span>
              </label>
              <ListText
                label="Nameservers"
                info="IP addresses, separated with commas, asked in this order. Empty uses the DNS servers of the Danbyte server. Outposts are not used for this."
                value={draft.dns_resolvers ?? []}
                onChange={(v) => set("dns_resolvers", v)}
                placeholder="10.0.0.65, 10.0.0.66"
              />
            </div>
          )}
        </>
      )}
    </MonitoringCard>
  )
}

export function AlertingCard() {
  return (
    <MonitoringCard
      title="Alerting"
      fields={[
        "group_notifications",
        "group_threshold",
        "root_cause_enabled",
        "root_cause_hold_seconds",
        "root_cause_hold_mode",
        "renotify_enabled",
        "renotify_interval_minutes",
        "escalate_enabled",
        "escalate_after_minutes",
      ]}
    >
      {({ draft, set }) => (
        <>
          {/* Grouping */}
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.group_notifications}
              onCheckedChange={(v) => set("group_notifications", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Group alerts</span>
              <span className="text-[11px] text-muted-foreground">
                If one check run opens many alerts, each channel gets one
                message with all of them.
              </span>
            </span>
          </label>
          {draft.group_notifications && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="Group from (alerts)"
                value={draft.group_threshold}
                onChange={(v) => set("group_threshold", v)}
              />
            </div>
          )}

          {/* Root cause (#450) */}
          <div className="flex items-center gap-2">
            <Checkbox
              id="root-cause-enabled"
              checked={draft.root_cause_enabled}
              onCheckedChange={(v) => set("root_cause_enabled", !!v)}
            />
            <Label
              htmlFor="root-cause-enabled"
              className="text-sm font-medium whitespace-nowrap"
            >
              Find the root cause
            </Label>
            <InfoTip>
              If an upstream device is down, its alert is sent and the alerts
              behind it are not. You get another message when it is back. Set
              the upstream devices under Device dependencies.
            </InfoTip>
          </div>
          {draft.root_cause_enabled && (
            <div className="ml-6 grid max-w-md grid-cols-2 gap-3">
              <NumberField
                label="Hold alerts for"
                unit="s"
                min={0}
                info="How long an alert waits for the check of the upstream device. 0 sends it at once."
                value={draft.root_cause_hold_seconds}
                onChange={(v) => set("root_cause_hold_seconds", v)}
              />
              <HoldModeSelect
                value={draft.root_cause_hold_mode}
                onChange={(v) => set("root_cause_hold_mode", v)}
              />
            </div>
          )}

          {/* Renotify */}
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.renotify_enabled}
              onCheckedChange={(v) => set("renotify_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Send reminders</span>
              <span className="text-[11px] text-muted-foreground">
                For open alerts that nobody has acknowledged or silenced.
              </span>
            </span>
          </label>
          {draft.renotify_enabled && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="Every (minutes)"
                value={draft.renotify_interval_minutes}
                onChange={(v) => set("renotify_interval_minutes", v)}
              />
            </div>
          )}

          {/* Escalation */}
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.escalate_enabled}
              onCheckedChange={(v) => set("escalate_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Escalate old alerts</span>
              <span className="text-[11px] text-muted-foreground">
                Alerts that nobody has acknowledged become{" "}
                <span className="font-medium">critical</span>.
              </span>
            </span>
          </label>
          {draft.escalate_enabled && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="After (minutes)"
                value={draft.escalate_after_minutes}
                onChange={(v) => set("escalate_after_minutes", v)}
              />
            </div>
          )}
        </>
      )}
    </MonitoringCard>
  )
}

export function CertificateAlertsCard() {
  return (
    <MonitoringCard
      title="Certificates"
      description="Alerts before a certificate expires: on addresses that a check reads, on watched endpoints, and for certificates you assigned to an object."
      fields={[
        "cert_expiry_alerts_enabled",
        "cert_expiry_warning_days",
        "cert_expiry_critical_days",
        "cert_binding_stale_days",
      ]}
    >
      {({ draft, set }) => (
        <>
          <label className="flex items-center gap-2">
            <Checkbox
              checked={draft.cert_expiry_alerts_enabled}
              onCheckedChange={(v) => set("cert_expiry_alerts_enabled", !!v)}
            />
            <span className="text-sm font-medium">
              Alert before a certificate expires
            </span>
          </label>
          {draft.cert_expiry_alerts_enabled && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <NumberField
                label="Warning"
                unit="days"
                min={1}
                info="Days before the end. Certificates that are renewed later than this alert each time."
                value={draft.cert_expiry_warning_days}
                onChange={(v) => set("cert_expiry_warning_days", v)}
              />
              <NumberField
                label="Critical"
                unit="days"
                value={draft.cert_expiry_critical_days}
                onChange={(v) => set("cert_expiry_critical_days", v)}
              />
              <NumberField
                label="Not seen for"
                unit="days"
                min={1}
                info="After that, an address no longer counts as using the certificate. A watched endpoint gets an alert that its certificate can't be read."
                value={draft.cert_binding_stale_days}
                onChange={(v) => set("cert_binding_stale_days", v)}
              />
            </div>
          )}
        </>
      )}
    </MonitoringCard>
  )
}

export function FlappingCard() {
  return (
    <MonitoringCard
      title="Flapping"
      fields={[
        "flap_threshold",
        "flap_window_minutes",
        "auto_clear_flapping",
        "auto_clear_flapping_after_minutes",
        "flap_exclude_ip_statuses",
      ]}
    >
      {({ draft, set }) => (
        <>
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">
              A check that fails{" "}
              <span className="font-medium">{draft.flap_threshold || 5}</span>{" "}
              times in{" "}
              <span className="font-medium">
                {draft.flap_window_minutes || 30}
              </span>{" "}
              minutes is <span className="font-medium">flapping</span>. Danbyte
              then sends no more reminders until someone confirms that the check
              is fine.
            </p>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <NumberField
                label="Flapping after (failures)"
                hint="0 = never."
                value={draft.flap_threshold}
                onChange={(v) => set("flap_threshold", v)}
              />
              <NumberField
                label="Within (minutes)"
                value={draft.flap_window_minutes}
                onChange={(v) => set("flap_window_minutes", v)}
              />
            </div>
            <label className="flex items-start gap-2">
              <Checkbox
                checked={draft.auto_clear_flapping}
                onCheckedChange={(v) => set("auto_clear_flapping", !!v)}
                className="mt-0.5"
              />
              <span className="flex flex-col">
                <span className="text-sm font-medium">
                  End flapping automatically
                </span>
                <span className="text-[11px] text-muted-foreground">
                  When the check is stable again. Off: someone must confirm it.
                </span>
              </span>
            </label>
            {draft.auto_clear_flapping && (
              <div className="ml-6 max-w-xs">
                <NumberField
                  label="Stable for (minutes)"
                  value={draft.auto_clear_flapping_after_minutes}
                  onChange={(v) => set("auto_clear_flapping_after_minutes", v)}
                />
              </div>
            )}

            {/* Flapping-monitor exclusions */}
            <div className="space-y-1.5 pt-1">
              <Label className="text-[11px] tracking-wide text-muted-foreground uppercase">
                Never flapping with this status
              </Label>
              <p className="text-[11px] text-muted-foreground">
                Useful for DHCP addresses, for example. You can exclude a single
                address on its Monitoring tab.
              </p>
              <StatusChecks
                value={draft.flap_exclude_ip_statuses}
                onChange={(v) => set("flap_exclude_ip_statuses", v)}
              />
            </div>
          </div>
        </>
      )}
    </MonitoringCard>
  )
}

export function AddressDiscoveryCard() {
  return (
    <MonitoringCard
      title="Address discovery"
      description="Danbyte pings the prefixes and adds addresses that answer. Turn it on for a prefix on its Monitoring tab."
      fields={[
        "discovery_enabled",
        "discovery_all_prefixes",
        "discovery_interval_minutes",
        "discovery_min_prefix_length",
        "cleanup_enabled",
        "cleanup_after_days",
      ]}
    >
      {({ draft, set }) => (
        <>
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.discovery_enabled}
              onCheckedChange={(v) => set("discovery_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="text-sm font-medium">Find new addresses</span>
          </label>
          {draft.discovery_enabled && (
            <div className="ml-6 space-y-3">
              <label className="flex items-start gap-2">
                <Checkbox
                  checked={draft.discovery_all_prefixes}
                  onCheckedChange={(v) => set("discovery_all_prefixes", !!v)}
                  className="mt-0.5"
                />
                <span className="flex flex-col">
                  <span className="text-sm font-medium">For all prefixes</span>
                  <span className="text-[11px] text-muted-foreground">
                    Off: only prefixes with{" "}
                    <span className="font-medium">auto-discover</span> on, and
                    their child prefixes.
                  </span>
                </span>
              </label>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <MinuteIntervalSelect
                  label="Every"
                  value={draft.discovery_interval_minutes}
                  onChange={(v) => set("discovery_interval_minutes", v)}
                />
                <NumberField
                  label="Largest prefix"
                  hint="A prefix larger than this is not pinged. 22 means /22."
                  value={draft.discovery_min_prefix_length}
                  onChange={(v) => set("discovery_min_prefix_length", v)}
                />
              </div>
            </div>
          )}

          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.cleanup_enabled}
              onCheckedChange={(v) => set("cleanup_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Delete old addresses</span>
              <span className="text-[11px] text-muted-foreground">
                Only addresses that Danbyte found itself. Addresses that users
                added stay.
              </span>
            </span>
          </label>
          {draft.cleanup_enabled && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="Not seen for (days)"
                value={draft.cleanup_after_days}
                onChange={(v) => set("cleanup_after_days", v)}
              />
            </div>
          )}
        </>
      )}
    </MonitoringCard>
  )
}

export function SnmpDiscoveryCard() {
  const vrfsQ = useQuery({
    queryKey: ["vrfs-picker"],
    queryFn: () => apiAll<VRFOption>("/api/vrfs/?picker=1"),
    staleTime: 5 * 60_000,
  })
  const vrfOptions = vrfsQ.data?.results ?? []
  return (
    <MonitoringCard
      title="SNMP discovery"
      fields={[
        "snmp_import_not_present",
        "snmp_update_only",
        "snmp_skip_unrouted_vlans",
        "snmp_default_vrf",
        "snmp_mac_from_fdb",
      ]}
    >
      {({ draft, set }) => (
        <>
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.snmp_import_not_present}
              onCheckedChange={(v) => set("snmp_import_not_present", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">
                Import ports of missing stack members
              </span>
              <span className="text-[11px] text-muted-foreground">
                Stack switches also report ports of members that are not
                installed.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.snmp_update_only}
              onCheckedChange={(v) => set("snmp_update_only", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Never add interfaces</span>
              <span className="text-[11px] text-muted-foreground">
                SNMP then only updates the MAC address, speed and VLAN of
                interfaces you have.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.snmp_skip_unrouted_vlans}
              onCheckedChange={(v) => set("snmp_skip_unrouted_vlans", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">
                Skip VLANs without routing
              </span>
              <span className="text-[11px] text-muted-foreground">
                Cisco switches list every VLAN as an interface. SVIs are still
                imported.
              </span>
            </span>
          </label>
          <FormCombobox
            label="Default VRF for discovered IPs"
            hint="If the interface and the device don't name a VRF."
            value={draft.snmp_default_vrf?.id ?? null}
            onChange={(v: string | null) =>
              set(
                "snmp_default_vrf",
                v
                  ? {
                      id: v,
                      name: vrfOptions.find((o) => o.id === v)?.name ?? "",
                    }
                  : null
              )
            }
            noneLabel="None"
            options={vrfOptions.map((o) => ({ value: o.id, label: o.name }))}
            searchPlaceholder="Search VRFs…"
            emptyText="No VRFs."
          />
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.snmp_mac_from_fdb}
              onCheckedChange={(v) => set("snmp_mac_from_fdb", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">
                Use the MAC address of the connected device
              </span>
              <span className="text-[11px] text-muted-foreground">
                Saves the MAC address learned on the port, not the address of
                the port itself. Ports with several MAC addresses are not
                changed.
              </span>
            </span>
          </label>
        </>
      )}
    </MonitoringCard>
  )
}

export function MacTrackingCard() {
  return (
    <MonitoringCard
      title="MAC tracking"
      fields={[
        "mac_port_display_limit",
        "mac_uplink_threshold",
        "mac_uplink_lldp",
        "mac_retention_days",
        "snmp_poll_interval_minutes",
      ]}
    >
      {({ draft, set }) => (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <NumberField
              label="MAC addresses shown per port"
              info="0 shows all."
              value={draft.mac_port_display_limit}
              onChange={(v) => set("mac_port_display_limit", v)}
            />
            <NumberField
              label="Uplink if more than"
              unit="MACs"
              info="A port with more MAC addresses than this is an uplink. 0 turns this off."
              value={draft.mac_uplink_threshold}
              onChange={(v) => set("mac_uplink_threshold", v)}
            />
          </div>
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.mac_uplink_lldp}
              onCheckedChange={(v) => set("mac_uplink_lldp", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">
                Ports with a switch as LLDP neighbour are uplinks
              </span>
              <span className="text-[11px] text-muted-foreground">
                A port with an IP phone is not an uplink.
              </span>
            </span>
          </label>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <NumberField
              label="Delete MACs not seen for"
              unit="days"
              info="Until then you see them in the history of the port."
              min={1}
              value={draft.mac_retention_days}
              onChange={(v) => set("mac_retention_days", v)}
            />
            <FormSelect
              label="Poll devices every"
              info="For all devices that this server polls, with MAC table and interface counters. Outposts poll their own devices."
              value={String(draft.snmp_poll_interval_minutes)}
              onChange={(v: string | null) =>
                set("snmp_poll_interval_minutes", Number(v ?? 0))
              }
              options={SNMP_POLL_OPTIONS}
            />
          </div>
        </>
      )}
    </MonitoringCard>
  )
}

export function SwitchPortCard() {
  return (
    <MonitoringCard
      title="Switch port suggestions"
      description="Suggests the switch port of each IP address, from the ARP and MAC tables."
      fields={["arp_source_devices"]}
    >
      {({ draft, saved, patch }) => (
        <>
          {(draft.arp_source_devices_detail ?? []).length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {(draft.arp_source_devices_detail ?? []).map((d) => (
                <span
                  key={d.id}
                  // Dashed until Save has actually written it - the saved
                  // list is whatever the server last returned.
                  className={cn(
                    "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs",
                    (saved.arp_source_devices ?? []).includes(d.id)
                      ? "border-border"
                      : "border-dashed border-primary/60"
                  )}
                >
                  {d.name}
                  <button
                    type="button"
                    aria-label={`Remove ${d.name}`}
                    className="text-muted-foreground hover:text-foreground"
                    onClick={() =>
                      patch((cur) => ({
                        arp_source_devices: (
                          cur.arp_source_devices ?? []
                        ).filter((id) => id !== d.id),
                        arp_source_devices_detail: (
                          cur.arp_source_devices_detail ?? []
                        ).filter((x) => x.id !== d.id),
                      }))
                    }
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
          <DevicePicker
            label="Routers for the ARP table"
            value={null}
            excludeIds={draft.arp_source_devices ?? []}
            onPickMany={(items) => {
              // The picker hands the display names over with the ids, so the
              // chips show the real devices at once - dashed until Save.
              patch((cur) => {
                const have = new Set(cur.arp_source_devices ?? [])
                const fresh = items.filter((o) => !have.has(o.id))
                return {
                  arp_source_devices: [
                    ...(cur.arp_source_devices ?? []),
                    ...fresh.map((o) => o.id),
                  ],
                  arp_source_devices_detail: [
                    ...(cur.arp_source_devices_detail ?? []),
                    ...fresh.map((o) => ({ id: o.id, name: o.label })),
                  ],
                }
              })
            }}
            onChange={() => {}}
          />
          <p className="text-[11px] text-muted-foreground">
            Add the routers and firewalls of the network. A switch that does not
            route knows few IP addresses itself. Empty uses the ARP table of
            each switch. To leave out a port, set{" "}
            <span className="font-medium">Uplink</span> to{" "}
            <span className="font-medium">Always</span> on the interface.
          </p>
        </>
      )}
    </MonitoringCard>
  )
}

/** Saves as it changes. */
export function HostDiscoveryCard() {
  return (
    <SettingsCard
      title="Host discovery"
      description={
        <>
          How Danbyte may read hosts.{" "}
          <Link to="/discovery" className="link">
            A profile
          </Link>{" "}
          decides what is read, from which hosts and when. Changes here are
          saved at once.
        </>
      }
    >
      <HostDiscoverySettings />
    </SettingsCard>
  )
}

const parseList = (text: string) =>
  text
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean)

/**
 * A comma-separated list typed as free text. The text is kept as typed -
 * rebuilding it from the parsed list on every keystroke would swallow the
 * comma the moment it is typed - and only follows `value` when that changes
 * to something the text does not already say (a load, a reset).
 */
function ListText({
  label,
  info,
  value,
  onChange,
  placeholder,
}: {
  label: string
  info?: ReactNode
  value: readonly string[]
  onChange: (v: string[]) => void
  placeholder?: string
}) {
  const [text, setText] = useState(value.join(", "))
  const joined = value.join(",")
  useEffect(() => {
    setText((t) => (parseList(t).join(",") === joined ? t : value.join(", ")))
    // `joined` stands for `value`: a new array with the same items is no change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [joined])
  return (
    <FormText
      label={label}
      info={info}
      value={text}
      onChange={(v) => {
        setText(v)
        onChange(parseList(v))
      }}
      placeholder={placeholder}
    />
  )
}

/** "Poll devices every" - the scheduled SNMP poll intervals the server
 * accepts. */
export const SNMP_POLL_OPTIONS = [
  { value: "0", label: "Off" },
  { value: "15", label: "15 minutes" },
  { value: "30", label: "30 minutes" },
  { value: "60", label: "1 hour" },
]

function NumberField({
  label,
  hint,
  info,
  unit,
  min = 0,
  value,
  onChange,
}: {
  label: string
  hint?: string
  /** The why, behind an (i) beside the label. */
  info?: ReactNode
  /** A unit after the input ("MACs", "days") - the label reads into it. */
  unit?: string
  min?: number
  value: number
  onChange: (v: number) => void
}) {
  // The label names the input (#461).
  const id = useId()
  const hintId = hint ? `${id}-hint` : undefined
  const input = (
    <Input
      id={id}
      aria-describedby={hintId}
      type="number"
      min={min}
      value={value}
      onChange={(e) => onChange(Number(e.target.value))}
      className={cn("h-8 text-sm", unit && "w-24")}
    />
  )
  return (
    <div className="space-y-1">
      {/* The (i) sits beside the label, not in it: inside, it would be read
          out as part of the input's name. */}
      <span className="flex items-center gap-1">
        <Label htmlFor={id} className="text-xs whitespace-nowrap">
          {label}
        </Label>
        {info && <InfoTip>{info}</InfoTip>}
      </span>
      {unit ? (
        <div className="flex items-center gap-2">
          {input}
          <span className="text-xs text-muted-foreground">{unit}</span>
        </div>
      ) : (
        input
      )}
      {hint && (
        <p id={hintId} className="text-[10px] text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  )
}

/** When a root-cause hold applies (#450). */
function HoldModeSelect({
  value,
  onChange,
}: {
  value: MonitoringSettings["root_cause_hold_mode"]
  onChange: (v: MonitoringSettings["root_cause_hold_mode"]) => void
}) {
  const id = useId()
  return (
    <div className="space-y-1">
      <span className="flex items-center gap-1">
        <Label
          id={`${id}-label`}
          htmlFor={id}
          className="text-xs whitespace-nowrap"
        >
          {" "}
          Hold when{" "}
        </Label>
        <InfoTip>
          Upstream not confirmed: only if an upstream device fails or was not
          confirmed as up. Danbyte then checks it again. Always: every alert of
          a device with an upstream device.
        </InfoTip>
      </span>
      <Select
        value={value}
        onValueChange={(v) =>
          onChange(v as MonitoringSettings["root_cause_hold_mode"])
        }
      >
        <SelectTrigger
          id={id}
          aria-labelledby={`${id}-label ${id}`}
          className="h-8 text-sm"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="smart">Upstream not confirmed</SelectItem>
          <SelectItem value="always">Always</SelectItem>
        </SelectContent>
      </Select>
    </div>
  )
}

// A named-cadence picker over a numeric value, with a "Custom (N)" fallback so
// any value set elsewhere still round-trips.
function CadenceSelect({
  label,
  hint,
  value,
  unit,
  options,
  onChange,
}: {
  label: string
  hint?: string
  value: number
  unit: string
  options: { value: string; label: string }[]
  onChange: (v: number) => void
}) {
  const known = options.some((o) => o.value === String(value))
  // The label names the select (#461).
  const id = useId()
  const hintId = hint ? `${id}-hint` : undefined
  return (
    <div className="space-y-1">
      <Label id={`${id}-label`} htmlFor={id} className="text-xs">
        {label}
      </Label>
      <Select value={String(value)} onValueChange={(v) => onChange(Number(v))}>
        <SelectTrigger
          id={id}
          aria-labelledby={`${id}-label ${id}`}
          aria-describedby={hintId}
          className="h-8 text-sm"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {!known && (
            <SelectItem value={String(value)}>
              Custom ({value} {unit})
            </SelectItem>
          )}
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {hint && (
        <p id={hintId} className="text-[10px] text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  )
}

function IntervalSelect(props: {
  label: string
  hint?: string
  value: number
  onChange: (v: number) => void
}) {
  return <CadenceSelect {...props} unit="s" options={INTERVALS} />
}

function MinuteIntervalSelect(props: {
  label: string
  hint?: string
  value: number
  onChange: (v: number) => void
}) {
  return <CadenceSelect {...props} unit="min" options={MINUTE_INTERVALS} />
}
