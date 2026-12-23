import { useEffect, useId, useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  AvailabilityFrame,
  MonitoringSettings,
  VRFOption,
} from "@/lib/api"
import { Button } from "@/components/ui/button"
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
import { SettingsGrid, cardAnchor } from "@/components/settings/settings-card"
import { CatalogLevel } from "@/components/settings/levels"
import { HostDiscoverySettings } from "@/components/discovery/host-discovery-settings"
import { INTERVALS } from "./check-fields"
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

export function MonitoringSettingsForm() {
  const qc = useQueryClient()
  const settingsQ = useQuery({
    queryKey: ["monitoring-settings"],
    queryFn: () => api<MonitoringSettings>("/api/monitoring/settings/"),
  })
  const vrfsQ = useQuery({
    queryKey: ["vrfs-picker"],
    queryFn: () => apiAll<VRFOption>("/api/vrfs/?picker=1"),
    staleTime: 5 * 60_000,
  })
  const statusesQ = useQuery({
    queryKey: ["statuses-all"],
    queryFn: () => apiAll<IpStatus>("/api/statuses/"),
    staleTime: 5 * 60_000,
  })

  const [draft, setDraft] = useState<MonitoringSettings | null>(null)
  useEffect(() => {
    if (settingsQ.data) setDraft(settingsQ.data)
  }, [settingsQ.data])
  // IP statuses only, plus any already ticked so it can still be unticked.
  const ipStatuses = (statusesQ.data?.results ?? []).filter(
    (s) =>
      s.available_to.includes("ipaddress") ||
      draft?.skip_ip_statuses.includes(s.id) ||
      draft?.flap_exclude_ip_statuses.includes(s.id)
  )

  const save = useMutation({
    mutationFn: (body: Partial<MonitoringSettings>) =>
      api<MonitoringSettings>("/api/monitoring/settings/", {
        method: "PATCH",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["monitoring-settings"], data)
      qc.invalidateQueries({ queryKey: ["monitoring-stats"] })
      // The MAC lists apply the MAC tracking settings when served (#305).
      for (const queryKey of [
        ["device-macs"],
        ["interface-macs"],
        ["mac"],
        ["mac-sightings"],
      ])
        void qc.invalidateQueries({ queryKey })
      toast.success("Monitoring settings saved")
    },
    onError: (err) => apiErrorToast(err),
  })

  if (!draft) return <Loading />

  const vrfOptions = vrfsQ.data?.results ?? []

  const set = <K extends keyof MonitoringSettings>(
    k: K,
    v: MonitoringSettings[K]
  ) => setDraft({ ...draft, [k]: v })

  const toggleSkip = (id: string) => {
    const has = draft.skip_ip_statuses.includes(id)
    set(
      "skip_ip_statuses",
      has
        ? draft.skip_ip_statuses.filter((x) => x !== id)
        : [...draft.skip_ip_statuses, id]
    )
  }

  const toggleFlapExclude = (id: string) => {
    const has = draft.flap_exclude_ip_statuses.includes(id)
    set(
      "flap_exclude_ip_statuses",
      has
        ? draft.flap_exclude_ip_statuses.filter((x) => x !== id)
        : [...draft.flap_exclude_ip_statuses, id]
    )
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate({
          global_enabled: draft.global_enabled,
          default_interval_seconds: Number(draft.default_interval_seconds),
          stale_after_scans: Number(draft.stale_after_scans),
          stale_after_days: Number(draft.stale_after_days),
          skip_ip_statuses: draft.skip_ip_statuses,
          snmp_import_not_present: draft.snmp_import_not_present,
          snmp_update_only: draft.snmp_update_only,
          snmp_skip_unrouted_vlans: draft.snmp_skip_unrouted_vlans,
          snmp_mac_from_fdb: draft.snmp_mac_from_fdb,
          snmp_default_vrf_id: draft.snmp_default_vrf?.id ?? null,
          dns_sync_enabled: draft.dns_sync_enabled,
          dns_clear_on_missing: draft.dns_clear_on_missing,
          dns_preserve_if_alive: draft.dns_preserve_if_alive,
          dns_resolvers: draft.dns_resolvers,
          renotify_enabled: draft.renotify_enabled,
          renotify_interval_minutes: Number(draft.renotify_interval_minutes),
          escalate_enabled: draft.escalate_enabled,
          escalate_after_minutes: Number(draft.escalate_after_minutes),
          flap_threshold: Number(draft.flap_threshold),
          flap_window_minutes: Number(draft.flap_window_minutes),
          availability_frame: draft.availability_frame,
          fast_lane_max_checks: Number(draft.fast_lane_max_checks),
          auto_clear_flapping: draft.auto_clear_flapping,
          auto_clear_flapping_after_minutes: Number(
            draft.auto_clear_flapping_after_minutes
          ),
          group_notifications: draft.group_notifications,
          group_threshold: Number(draft.group_threshold),
          root_cause_enabled: draft.root_cause_enabled,
          root_cause_hold_seconds: Number(draft.root_cause_hold_seconds),
          root_cause_hold_mode: draft.root_cause_hold_mode,
          discovery_enabled: draft.discovery_enabled,
          discovery_min_prefix_length: Number(
            draft.discovery_min_prefix_length
          ),
          discovery_interval_minutes: Number(draft.discovery_interval_minutes),
          discovery_all_prefixes: draft.discovery_all_prefixes,
          cleanup_enabled: draft.cleanup_enabled,
          cleanup_after_days: Number(draft.cleanup_after_days),
          flap_exclude_ip_statuses: draft.flap_exclude_ip_statuses,
          arp_source_devices: draft.arp_source_devices ?? [],
          engine_offline_after_minutes: Number(
            draft.engine_offline_after_minutes
          ),
          mac_port_display_limit: Number(draft.mac_port_display_limit),
          mac_uplink_threshold: Number(draft.mac_uplink_threshold),
          mac_uplink_lldp: draft.mac_uplink_lldp,
          mac_retention_days: Number(draft.mac_retention_days),
          snmp_poll_interval_minutes: Number(draft.snmp_poll_interval_minutes),
        })
      }}
    >
      {/* Masonry: the groups pack into balanced columns instead of one narrow
          stack, so a wide screen isn't ~70% empty. */}
      <SettingsGrid>
        <Section title="Schedule">
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.global_enabled}
              onCheckedChange={(v) => set("global_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">
                Global schedule enabled
              </span>
              <span className="text-[11px] text-muted-foreground">
                Master switch that “Follow global” checks obey.
              </span>
            </span>
          </label>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <IntervalSelect
              label="Default check interval"
              hint="New checks inherit this cadence"
              value={draft.default_interval_seconds}
              onChange={(v) => set("default_interval_seconds", v)}
            />
            <NumberField
              label="Stale after N scans"
              hint="Down this many checks → stale (0 = off)"
              value={draft.stale_after_scans}
              onChange={(v) => set("stale_after_scans", v)}
            />
            <NumberField
              label="Stale after N days"
              hint="Down this long → stale (0 = off)"
              value={draft.stale_after_days}
              onChange={(v) => set("stale_after_days", v)}
            />
            <NumberField
              label="Outpost offline after"
              unit="minutes"
              hint="No contact this long → offline alert (0 = 3× its poll interval)"
              value={draft.engine_offline_after_minutes}
              onChange={(v) => set("engine_offline_after_minutes", v)}
            />
            <FormSelect
              label="Availability window"
              hint="What list pages' Availability column covers"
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
        </Section>

        <Section
          title="Skip these IP statuses"
          hint={
            <>
              IPs whose status is ticked are not checked - they show as{" "}
              <span className="font-medium">Skipped</span>.
            </>
          }
        >
          <div className="flex flex-wrap gap-x-5 gap-y-1.5">
            {ipStatuses.map((s) => (
              <label key={s.id} className="flex items-center gap-2 text-[13px]">
                <Checkbox
                  checked={draft.skip_ip_statuses.includes(s.id)}
                  onCheckedChange={() => toggleSkip(s.id)}
                />
                <span>{s.name}</span>
              </label>
            ))}
            {statusesQ.data && ipStatuses.length === 0 && (
              <span className="text-[13px] text-muted-foreground">
                No IP statuses defined yet.
              </span>
            )}
          </div>
        </Section>

        <Section title="SNMP discovery">
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.snmp_import_not_present}
              onCheckedChange={(v) => set("snmp_import_not_present", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">
                Import pre-allocated ports
              </span>
              <span className="text-[11px] text-muted-foreground">
                Stackable switches report ports for members that aren't
                installed. Off = drift and sync skip them.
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
              <span className="text-sm font-medium">
                Only update existing interfaces
              </span>
              <span className="text-[11px] text-muted-foreground">
                SNMP never adds ports - drift and sync touch fields (MAC, speed,
                VLAN) on ports you created.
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
                Skip unrouted VLAN pseudo-interfaces
              </span>
              <span className="text-[11px] text-muted-foreground">
                Cisco lists every L2 VLAN in the interface table. Routed SVIs
                stay.
              </span>
            </span>
          </label>
          <FormCombobox
            label="Default VRF for discovered IPs"
            hint="When neither the interface nor a binding names one"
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
                Interface MAC from the MAC table
              </span>
              <span className="text-[11px] text-muted-foreground">
                The address learned on the port (the attached device) instead of
                the port's own hardware MAC. Ports with several learners are
                left alone.
              </span>
            </span>
          </label>
        </Section>

        <Section title="MAC tracking">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <NumberField
              label="MACs shown per port"
              info="0 = all"
              value={draft.mac_port_display_limit}
              onChange={(v) => set("mac_port_display_limit", v)}
            />
            <NumberField
              label="Uplink above"
              unit="MACs"
              info="A port that learns more MACs than this counts as an uplink; 0 turns the count rule off."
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
                LLDP switch neighbours mark uplinks
              </span>
              <span className="text-[11px] text-muted-foreground">
                An IP phone stays an access port.
              </span>
            </span>
          </label>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <NumberField
              label="Forget MACs unseen for"
              unit="days"
              info="Gone MACs stay this long as each port's history."
              min={1}
              value={draft.mac_retention_days}
              onChange={(v) => set("mac_retention_days", v)}
            />
            <FormSelect
              label="Poll devices every"
              info="Polls every device the core polls, MAC table and interface counters included. Devices an Outpost polls are left to it."
              value={String(draft.snmp_poll_interval_minutes)}
              onChange={(v: string | null) =>
                set("snmp_poll_interval_minutes", Number(v ?? 0))
              }
              options={SNMP_POLL_OPTIONS}
            />
          </div>
        </Section>

        <Section title="Reverse DNS">
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.dns_sync_enabled}
              onCheckedChange={(v) => set("dns_sync_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Sync reverse DNS</span>
              <span className="text-[11px] text-muted-foreground">
                Resolve each monitored IP's PTR and store it as the IP's DNS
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
                  Keep the existing name when a lookup fails but the IP is up
                </span>
              </label>
              <label className="flex items-start gap-2">
                <Checkbox
                  checked={draft.dns_clear_on_missing}
                  onCheckedChange={(v) => set("dns_clear_on_missing", !!v)}
                  className="mt-0.5"
                />
                <span className="text-[13px]">
                  Clear the DNS name when the lookup returns nothing
                </span>
              </label>
              <ListText
                label="Nameservers"
                info="IP addresses, comma separated, asked in this order. They are queried directly, so this machine does not need DNS configured itself - which is the point on a split-horizon network where the host resolves the wrong view. Leave empty to use the host's own resolver. Note that PTR lookups always run here, never on an Outpost."
                value={draft.dns_resolvers ?? []}
                onChange={(v) => set("dns_resolvers", v)}
                placeholder="10.0.0.45, 10.0.0.46"
              />
            </div>
          )}
        </Section>

        <Section title="Alerting">
          {/* Grouping */}
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.group_notifications}
              onCheckedChange={(v) => set("group_notifications", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Group alert bursts</span>
              <span className="text-[11px] text-muted-foreground">
                When one scan opens many alerts (e.g. a switch dies), send one
                digest per channel instead of a storm.
              </span>
            </span>
          </label>
          {draft.group_notifications && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="Group threshold"
                hint="New alerts in a batch before grouping"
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
              Root-cause alerting
            </Label>
            <InfoTip>
              A device whose upstream is down is explained by it: its alerts
              stay on the Alerts page but are not sent, and one root-cause
              message goes out instead, with one more on recovery. Does nothing
              until device dependencies exist.
            </InfoTip>
          </div>
          {draft.root_cause_enabled && (
            <div className="ml-6 grid max-w-sm grid-cols-2 gap-3">
              <NumberField
                label="Hold"
                unit="s"
                min={0}
                info="How long an alert of a device with upstreams waits for its upstreams' checks before it is sent. 0 sends at once."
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
              <span className="text-sm font-medium">
                Renotify firing alerts
              </span>
              <span className="text-[11px] text-muted-foreground">
                Re-send a reminder for alerts still firing and unacknowledged.
                Acknowledging or silencing one stops its reminders.
              </span>
            </span>
          </label>
          {draft.renotify_enabled && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="Renotify every (min)"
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
              <span className="text-sm font-medium">Escalate stale alerts</span>
              <span className="text-[11px] text-muted-foreground">
                Bump an alert to <span className="font-medium">critical</span>{" "}
                if it stays firing and unacknowledged too long.
              </span>
            </span>
          </label>
          {draft.escalate_enabled && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="Escalate after (min)"
                value={draft.escalate_after_minutes}
                onChange={(v) => set("escalate_after_minutes", v)}
              />
            </div>
          )}

          {/* The fast lane */}
          <div className="space-y-2">
            <div className="flex flex-col">
              <span className="text-sm font-medium">Fast lane</span>
              <span className="text-[11px] text-muted-foreground">
                Checks with an interval under a minute run from a long-lived
                process instead of the minute beat. This caps how many; the rest
                run at their fallback interval. 0 turns it off.
              </span>
            </div>
            <div className="max-w-xs">
              <NumberField
                label="Sub-minute checks"
                hint="Per tenant"
                value={draft.fast_lane_max_checks}
                onChange={(v) => set("fast_lane_max_checks", v)}
              />
            </div>
          </div>

          {/* Flap dampening */}
          <div className="space-y-2">
            <div className="flex flex-col">
              <span className="text-sm font-medium">Flapping</span>
              <span className="text-[11px] text-muted-foreground">
                A check that goes bad{" "}
                <span className="font-medium">
                  {draft.flap_threshold || 5}+
                </span>{" "}
                times within{" "}
                <span className="font-medium">
                  {draft.flap_window_minutes || 30}
                </span>{" "}
                minutes is <span className="font-medium">flapping</span>: a pill
                on every list, its alert stops reminding. It stays flagged until
                somebody confirms it is fine. Set the threshold to 0 to disable.
              </span>
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <NumberField
                label="Flap threshold"
                hint="Reopens before flagging (0 = off)"
                value={draft.flap_threshold}
                onChange={(v) => set("flap_threshold", v)}
              />
              <NumberField
                label="Flap window (min)"
                hint="Window the reopens are counted over"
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
                <span className="text-sm font-medium">Auto-clear flapping</span>
                <span className="text-[11px] text-muted-foreground">
                  Clear the flag on its own once the check has been quiet long
                  enough. Off keeps it until an operator confirms.
                </span>
              </span>
            </label>
            {draft.auto_clear_flapping && (
              <div className="ml-6 max-w-xs">
                <NumberField
                  label="Quiet for (min)"
                  value={draft.auto_clear_flapping_after_minutes}
                  onChange={(v) => set("auto_clear_flapping_after_minutes", v)}
                />
              </div>
            )}

            {/* Flapping-monitor exclusions */}
            <div className="space-y-1.5 pt-1">
              <Label className="text-[11px] tracking-wide text-muted-foreground uppercase">
                Exclude statuses from the flapping monitor
              </Label>
              <p className="text-[11px] text-muted-foreground">
                IPs with a ticked status are never surfaced as flapping - handy
                for <span className="font-medium">DHCP scopes</span> and other
                expected-churn ranges. (Exclude a single IP from its Monitoring
                tab.)
              </p>
              <div className="flex flex-wrap gap-x-5 gap-y-1.5">
                {ipStatuses.map((s) => (
                  <label
                    key={s.id}
                    className="flex items-center gap-2 text-[13px]"
                  >
                    <Checkbox
                      checked={draft.flap_exclude_ip_statuses.includes(s.id)}
                      onCheckedChange={() => toggleFlapExclude(s.id)}
                    />
                    <span>{s.name}</span>
                  </label>
                ))}
                {statusesQ.data && ipStatuses.length === 0 && (
                  <span className="text-[13px] text-muted-foreground">
                    No IP statuses defined yet.
                  </span>
                )}
              </div>
            </div>
          </div>
        </Section>

        <Section
          title="Address discovery"
          hint="The ping sweep that finds live addresses in prefixes and records them, and the cleanup of discovered ones. Turn it on per prefix from its Monitoring tab."
        >
          <label className="flex items-start gap-2">
            <Checkbox
              checked={draft.discovery_enabled}
              onCheckedChange={(v) => set("discovery_enabled", !!v)}
              className="mt-0.5"
            />
            <span className="flex flex-col">
              <span className="text-sm font-medium">Subnet discovery</span>
              <span className="text-[11px] text-muted-foreground">
                Periodically ICMP-sweep prefixes flagged{" "}
                <span className="font-medium">auto-discover</span> and create
                IPs for responders not yet recorded.
              </span>
            </span>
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
                  <span className="text-sm font-medium">
                    Auto-discover all prefixes
                  </span>
                  <span className="text-[11px] text-muted-foreground">
                    Sweep every prefix by default - no per-prefix toggle needed.
                    Off: only prefixes you flag{" "}
                    <span className="font-medium">auto-discover</span> (and
                    their child prefixes) are swept.
                  </span>
                </span>
              </label>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <MinuteIntervalSelect
                  label="Discover interval"
                  hint="How often each prefix is swept"
                  value={draft.discovery_interval_minutes}
                  onChange={(v) => set("discovery_interval_minutes", v)}
                />
                <NumberField
                  label="Smallest prefix length"
                  hint="Largest subnet to sweep (e.g. 22 = /22)"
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
              <span className="text-sm font-medium">Stale auto-cleanup</span>
              <span className="text-[11px] text-muted-foreground">
                Delete <span className="font-medium">discovered</span> IPs
                unreachable past the grace period. User-created IPs are never
                touched.
              </span>
            </span>
          </label>
          {draft.cleanup_enabled && (
            <div className="ml-6 max-w-xs">
              <NumberField
                label="Grace period (days)"
                hint="Unseen this long → removed"
                value={draft.cleanup_after_days}
                onChange={(v) => set("cleanup_after_days", v)}
              />
            </div>
          )}
        </Section>

        {/* Beside the sweep on purpose: both are "discovery", and an
            operator looking for one should find the other. Host discovery
            saves as it changes and holds no <form>, so it can sit in this
            one. */}
        <Section
          title="Host discovery"
          hint="Package inventory and service scans of devices and VMs, run by discovery profiles. Saved as you change it."
        >
          <HostDiscoverySettings />
        </Section>

        <Section
          title="Switch-link suggestions"
          hint="SNMP drift proposes which access port each known IP hangs off, joining an ARP table with each switch's MAC table."
        >
          {(draft.arp_source_devices_detail ?? []).length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {(draft.arp_source_devices_detail ?? []).map((d) => (
                <span
                  key={d.id}
                  // Dashed until Save has actually written it - the saved
                  // list is whatever the server last returned.
                  className={cn(
                    "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-xs",
                    (settingsQ.data?.arp_source_devices ?? []).includes(d.id)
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
                      // One atomic update: two set() calls in a row both
                      // spread the same stale draft, so the second silently
                      // discarded the first - the ids list never changed and
                      // saves went out empty (issue #127).
                      setDraft(
                        (cur) =>
                          cur && {
                            ...cur,
                            arp_source_devices: (
                              cur.arp_source_devices ?? []
                            ).filter((id) => id !== d.id),
                            arp_source_devices_detail: (
                              cur.arp_source_devices_detail ?? []
                            ).filter((x) => x.id !== d.id),
                          }
                      )
                    }
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}
          <DevicePicker
            label="Add ARP sources"
            value={null}
            excludeIds={draft.arp_source_devices ?? []}
            onPickMany={(items) => {
              // The picker hands the display names over with the ids, so the
              // chips show the real devices immediately - dashed until Save.
              // One atomic update (see the remove handler / issue #127).
              setDraft((cur) => {
                if (!cur) return cur
                const have = new Set(cur.arp_source_devices ?? [])
                const fresh = items.filter((o) => !have.has(o.id))
                if (!fresh.length) return cur
                return {
                  ...cur,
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
            On L2-only networks a switch's own ARP table is nearly empty - add
            the device(s) that actually route (gateways, firewalls); their
            merged tables feed every switch's suggestions. More than one matters
            when several firewalls each route part of the network. Leave empty
            to use each switch's own table.{" "}
            <span className="font-medium">Uplink: Always</span> on the interface
            form leaves a port out; <span className="font-medium">Never</span>{" "}
            keeps a busy one in.
          </p>
        </Section>
      </SettingsGrid>

      {/* Sticky, and named: every group above is one settings object, so one
          save is honest - but it must say so and stay reachable rather than
          hiding at the bottom of a long page. */}
      <div className="sticky bottom-0 -mx-4 mt-4 flex items-center gap-2 border-t border-border bg-background/95 px-4 py-3 backdrop-blur lg:-mx-6 lg:px-6">
        <span className="text-[11px] text-muted-foreground">
          Saves every monitoring group on this page.
        </span>
        <Button
          writes="PATCH /api/monitoring/settings/"
          type="submit"
          className="ml-auto"
          disabled={save.isPending}
        >
          {save.isPending ? "Saving…" : "Save monitoring settings"}
        </Button>
      </div>
    </form>
  )
}

/** One titled group. A card rather than a border-t divider, so the groups can
 * flow into a masonry grid and use the page width instead of stacking in one
 * narrow column. */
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

function Section({
  title,
  hint,
  children,
}: {
  title: string
  hint?: ReactNode
  children: ReactNode
}) {
  return (
    // The anchor lets a settings search result scroll to the group.
    <section
      id={cardAnchor(title)}
      className="scroll-mt-6 rounded-lg border border-border bg-card"
    >
      <header className="border-b border-border px-4 py-3">
        <div className="flex items-start justify-between gap-4">
          <h3 className="text-sm font-semibold">{title}</h3>
          <CatalogLevel title={title} />
        </div>
        {hint && <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>}
      </header>
      <div className="space-y-3 p-4">{children}</div>
    </section>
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
          Hold when
        </Label>
        <InfoTip>
          Smart holds only while an upstream is failing or has not been
          confirmed up within the hold, and asks for that upstream to be checked
          again. Always holds every alert of a device with upstreams.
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
          <SelectItem value="smart">Upstream unconfirmed</SelectItem>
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
