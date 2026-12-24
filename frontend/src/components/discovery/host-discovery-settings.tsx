import { PageGate } from "@/components/change-sets/write-gate"
import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { toSetting } from "@/lib/settings-catalog"
import { api } from "@/lib/api"
import type { DiscoverySettings, DiscoveryStatus } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { Switch } from "@/components/ui/switch"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { Button } from "@/components/ui/button"
import {
  AUTO_ACCEPT_INFO,
  AUTO_ACCEPT_MEANS,
  AUTO_ACCEPT_OPTIONS,
  AUTO_MAP_INFO,
  AUTO_MAP_OPTIONS,
} from "@/components/discovery/auto-accept"
import { FormSelect, FormTextarea, useFieldErrors } from "@/components/forms"
import { TimeCell } from "@/components/cells/time-ago"
import { Loading } from "@/components/loading"
import { useDiscoveryStatus } from "./status"

// Host discovery settings (#451), under Settings → Monitoring beside the
// address discovery sweep: the deployment switch (stored, or locked by
// DANBYTE_DISCOVERY_ENABLED), the tenant switch's state (changed on
// Settings → Integrations), the transports discovery may log in with,
// most secure first, nmap, and the deny subnets. The only place these are
// changed. Every control saves as it changes and nothing here is a <form>,
// so it can sit inside the monitoring settings form.

function SwitchRow({
  label,
  info,
  checked,
  disabled,
  reason,
  badge,
  onChange,
}: {
  label: string
  info: React.ReactNode
  checked: boolean
  disabled?: boolean
  /** Why it is disabled, in a tooltip over the switch. */
  reason?: string
  badge?: React.ReactNode
  onChange?: (v: boolean) => void
}) {
  const control = (
    <Switch
      checked={checked}
      disabled={disabled}
      onCheckedChange={onChange}
      aria-label={label}
    />
  )
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-2">
        <span className="text-xs whitespace-nowrap">{label}</span>
        <InfoTip>{info}</InfoTip>
        <span className="ml-auto">
          {disabled && reason ? (
            <Tooltip>
              {/* A Tooltip trigger overwrites data-state; the span keeps the
                switch's own. */}
              <TooltipTrigger asChild>
                <span className="inline-flex">{control}</span>
              </TooltipTrigger>
              <TooltipContent variant="panel">{reason}</TooltipContent>
            </Tooltip>
          ) : (
            control
          )}
        </span>
      </div>
      {badge && <div className="flex">{badge}</div>}
    </div>
  )
}

export function DeploymentRow({ status }: { status: DiscoveryStatus }) {
  const qc = useQueryClient()
  const d = status.deployment
  const save = useMutation({
    mutationFn: (enabled: boolean) =>
      api<DiscoveryStatus>("/api/discovery/deployment/", {
        method: "PATCH",
        body: JSON.stringify({ enabled }),
      }),
    onSuccess: (s) => {
      qc.setQueryData(["discovery", "status"], s)
      toast.success(
        s.deployment.enabled
          ? "Discovery is on for all tenants"
          : "Discovery is off for all tenants"
      )
    },
    onError: (err) => apiErrorToast(err),
  })
  const locked = d.source === "env"
  const badge = locked ? (
    <Badge variant={d.enabled ? "success" : "secondary"}>
      {d.enabled ? "On, set on the server" : "Off, set on the server"}
    </Badge>
  ) : null
  return (
    <div className="space-y-0.5">
      <SwitchRow
        label="All tenants"
        info={
          locked ? (
            <>
              Set by{" "}
              <code className="font-mono">DANBYTE_DISCOVERY_ENABLED</code> on
              the Danbyte server. Remove the variable there to change this here.
            </>
          ) : (
            <>Allows tenants to turn on Discovery.</>
          )
        }
        checked={d.enabled}
        disabled={locked || !d.can_change || save.isPending}
        reason={
          locked
            ? undefined
            : !d.can_change
              ? "Only administrators can change this."
              : undefined
        }
        badge={badge}
        onChange={(v) => save.mutate(v)}
      />
      {!locked && d.changed_at && (
        <p className="text-[11px] text-muted-foreground">
          {d.enabled ? "Turned on" : "Turned off"} by{" "}
          {d.changed_by || "someone"} <TimeCell iso={d.changed_at} />
        </p>
      )}
    </div>
  )
}

const TRANSPORT_INFO = {
  ssh_key:
    "Linux and Windows hosts, with an SSH key. You must accept the host key first. Tried before a password.",
  ssh_password:
    "Linux and Windows hosts, with a password. You must accept the host key first.",
  winrm:
    "For Windows hosts without SSH, with a client certificate. The server certificate is checked. Danbyte does not use plain HTTP, NTLM, Basic or CredSSP.",
}

export function TransportRows({ active }: { active: boolean }) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["discovery", "settings"],
    queryFn: () => api<DiscoverySettings>("/api/discovery/settings/"),
    enabled: active,
  })
  const save = useMutation({
    mutationFn: (patch: Partial<DiscoverySettings["transports"]>) =>
      api<DiscoverySettings>("/api/discovery/settings/", {
        method: "PATCH",
        body: JSON.stringify({ transports: patch }),
      }),
    onSuccess: (d) => {
      qc.setQueryData(["discovery", "settings"], d)
      toast.success("Saved")
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!active || !q.data?.transports) return null
  const s = q.data
  const t = s.transports
  const off = !s.can_change || save.isPending
  const why = !s.can_change
    ? "Only tenant administrators can change this."
    : undefined
  const winrmReason = s.winrm.available ? why : s.winrm.reason
  return (
    <div className="space-y-1.5 border-t border-border pt-2">
      <SwitchRow
        label="SSH key login"
        info={TRANSPORT_INFO.ssh_key}
        checked={t.ssh_key}
        disabled={off}
        reason={why}
        onChange={(v) => save.mutate({ ssh_key: v })}
      />
      <SwitchRow
        label="SSH password login"
        info={TRANSPORT_INFO.ssh_password}
        checked={t.ssh_password}
        disabled={off}
        reason={why}
        onChange={(v) => save.mutate({ ssh_password: v })}
      />
      <SwitchRow
        label="WinRM over HTTPS"
        info={TRANSPORT_INFO.winrm}
        checked={t.winrm && s.winrm.available}
        disabled={off || !s.winrm.available}
        reason={winrmReason}
        badge={
          !s.winrm.available ? (
            <Badge variant="secondary">{s.winrm.label}</Badge>
          ) : undefined
        }
        onChange={(v) => save.mutate({ winrm: v })}
      />
    </div>
  )
}

export function NmapRow({ active }: { active: boolean }) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["discovery", "settings"],
    queryFn: () => api<DiscoverySettings>("/api/discovery/settings/"),
    enabled: active,
  })
  const save = useMutation({
    mutationFn: (nmap: boolean) =>
      api<DiscoverySettings>("/api/discovery/settings/", {
        method: "PATCH",
        body: JSON.stringify({ nmap }),
      }),
    onSuccess: (d) => {
      qc.setQueryData(["discovery", "settings"], d)
      toast.success(d.nmap.enabled ? "nmap on" : "nmap off")
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!active || !q.data?.nmap) return null
  const s = q.data
  const n = s.nmap
  return (
    <div className="space-y-1.5 border-t border-border pt-2">
      <SwitchRow
        label="nmap"
        info={
          <>
            Uses nmap to recognize services better. Install nmap on the Danbyte
            server first. If Danbyte does not find it, set{" "}
            <code className="font-mono">NMAP_BINARY</code>. Only connect scans,
            without scripts.
          </>
        }
        checked={n.enabled}
        disabled={!s.can_change || !n.available || save.isPending}
        reason={
          !n.available
            ? n.reason
            : "Only tenant administrators can change this."
        }
        badge={
          <Badge
            variant={n.available ? "secondary" : "warning"}
            className="font-mono"
          >
            {n.label}
          </Badge>
        }
        onChange={(v) => save.mutate(v)}
      />
    </div>
  )
}

/** What profiles accept without a person, unless they have their own setting. */
export function AutoAcceptRow({ active }: { active: boolean }) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ["discovery", "settings"],
    queryFn: () => api<DiscoverySettings>("/api/discovery/settings/"),
    enabled: active,
  })
  const save = useMutation({
    mutationFn: (patch: { auto_accept?: string; auto_map?: string }) =>
      api<DiscoverySettings>("/api/discovery/settings/", {
        method: "PATCH",
        body: JSON.stringify(patch),
      }),
    onSuccess: (d) => {
      qc.setQueryData(["discovery", "settings"], d)
      void qc.invalidateQueries({ queryKey: ["discovery", "profiles"] })
      void qc.invalidateQueries({ queryKey: ["discovery", "profile"] })
      toast.success("Saved")
    },
    onError: (err) => apiErrorToast(err),
  })
  if (!active || !q.data?.auto_accept) return null
  const s = q.data
  return (
    <div className="space-y-2 border-t border-border pt-2">
      <FormSelect
        label="Accept findings automatically"
        value={s.auto_accept}
        onChange={(v) => v && save.mutate({ auto_accept: v })}
        options={AUTO_ACCEPT_OPTIONS}
        disabled={!s.can_change || save.isPending}
        hint={AUTO_ACCEPT_MEANS[s.auto_accept]}
        info={`${AUTO_ACCEPT_INFO} For profiles without a setting of their own. After a wider choice, authorise each profile again.`}
      />
      {s.auto_accept !== "off" && (
        <FormSelect
          label="Map software to its product"
          value={s.auto_map}
          onChange={(v) => v && save.mutate({ auto_map: v })}
          options={AUTO_MAP_OPTIONS}
          disabled={!s.can_change || save.isPending}
          info={AUTO_MAP_INFO}
        />
      )}
    </div>
  )
}

/** Deny subnets: CIDRs, any VRF, nothing in discovery ever contacts. */
export function DenySubnetsField({ active }: { active: boolean }) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const q = useQuery({
    queryKey: ["discovery", "settings"],
    queryFn: () => api<DiscoverySettings>("/api/discovery/settings/"),
    enabled: active,
  })
  const [text, setText] = useState<string | null>(null)
  const value = text ?? (q.data?.deny_subnets ?? []).join("\n")
  const save = useMutation({
    mutationFn: () =>
      api<DiscoverySettings>("/api/discovery/settings/", {
        method: "PATCH",
        body: JSON.stringify({
          deny_subnets: value
            .split(/[\s,]+/)
            .map((s) => s.trim())
            .filter(Boolean),
        }),
      }),
    onSuccess: (d) => {
      qc.setQueryData(["discovery", "settings"], d)
      toast.success("Saved")
      setText(null)
      reset()
    },
    onError: (err) => {
      if (handleApiError(err) !== null) apiErrorToast(err)
    },
  })
  if (!active || !q.data) return null
  const canChange = q.data.can_change
  return (
    <div className="space-y-1.5 border-t border-border pt-2">
      <FormTextarea
        label="Never scan these prefixes"
        rows={4}
        value={value}
        onChange={setText}
        placeholder="10.20.0.0/16"
        hint={canChange ? undefined : "read-only"}
        error={fieldErrors.deny_subnets}
        info="One prefix per line, in any VRF. The prefixes excluded from monitoring are never scanned either."
      />
      {canChange && text !== null && (
        <div className="flex justify-end gap-1.5">
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => {
              setText(null)
              reset()
            }}
          >
            Cancel
          </Button>
          <Button
            writes="PATCH /api/discovery/settings/"
            type="button"
            size="sm"
            disabled={save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? "Saving…" : "Save"}
          </Button>
        </div>
      )}
    </div>
  )
}

/** The tenant switch, read-only here: it is turned on and off with the
 *  other integrations. */
function TenantRow({ status }: { status: DiscoveryStatus }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-xs whitespace-nowrap">This tenant</span>
      <InfoTip>Turn it on or off under Settings → Integrations.</InfoTip>
      <span className="ml-auto flex items-center gap-2">
        <Badge variant={status.enabled ? "success" : "secondary"}>
          {status.enabled ? "On" : "Off"}
        </Badge>
        <Link {...toSetting("integrations.discovery")} className="link text-xs">
          Integrations
        </Link>
      </span>
    </div>
  )
}

/** Everything host discovery has to set, for one status answer. The
 *  deployment row always renders, so a deployment admin can switch it while
 *  the tenant switch is still off. */
export function HostDiscoveryBody({ status }: { status: DiscoveryStatus }) {
  return (
    <div className="space-y-2">
      <DeploymentRow status={status} />
      <TenantRow status={status} />
      {status.active ? (
        <>
          <TransportRows active />
          <NmapRow active />
          <AutoAcceptRow active />
          <DenySubnetsField active />
        </>
      ) : (
        <p className="border-t border-border pt-2 text-xs text-muted-foreground">
          {status.deployment_enabled
            ? "Off for this tenant."
            : "Off for all tenants."}
        </p>
      )}
    </div>
  )
}

/** Host discovery, as the monitoring settings show it. */
export function HostDiscoverySettings() {
  const status = useDiscoveryStatus()
  if (status.isLoading) return <Loading />
  if (!status.data?.deployment) return null
  return (
    <PageGate className="block">
      <HostDiscoveryBody status={status.data} />
    </PageGate>
  )
}
