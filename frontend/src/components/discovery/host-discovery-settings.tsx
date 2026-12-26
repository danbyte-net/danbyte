import { useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { toSetting } from "@/lib/settings-catalog"
import { api } from "@/lib/api"
import type { DiscoverySettings, DiscoveryStatus } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { changedOnly } from "@/lib/changed-only"
import { WriteGate } from "@/components/change-sets/write-gate"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { Switch } from "@/components/ui/switch"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { SettingsCard } from "@/components/settings/settings-card"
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
import { QueryError } from "@/components/query-error"
import { useDiscoveryStatus } from "./status"

// The Host discovery card (#451), under Settings → Monitoring beside the
// address discovery sweep: the deployment switch (stored, or locked by
// DANBYTE_DISCOVERY_ENABLED), the tenant switch's state (changed on
// Settings → Integrations), the transports discovery may log in with,
// most secure first, nmap, and the deny subnets. The only place these are
// changed.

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

function DeploymentRow({
  status,
  value,
  onChange,
}: {
  status: DiscoveryStatus
  value: boolean
  onChange: (v: boolean) => void
}) {
  const d = status.deployment
  const locked = d.source === "env"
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
        checked={value}
        disabled={locked || !d.can_change}
        reason={
          locked || d.can_change
            ? undefined
            : "Only administrators can change this."
        }
        badge={
          locked ? (
            <Badge variant={d.enabled ? "success" : "secondary"}>
              {d.enabled ? "On, set on the server" : "Off, set on the server"}
            </Badge>
          ) : null
        }
        onChange={onChange}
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

/** What the tenant's part of the card edits. */
interface Draft {
  ssh_key: boolean
  ssh_password: boolean
  winrm: boolean
  nmap: boolean
  auto_accept: DiscoverySettings["auto_accept"]
  auto_map: DiscoverySettings["auto_map"]
  /** As typed: one prefix per line. */
  deny: string
}

const draftOf = (s: DiscoverySettings): Draft => ({
  ssh_key: s.transports.ssh_key,
  ssh_password: s.transports.ssh_password,
  winrm: s.transports.winrm,
  nmap: s.nmap.enabled,
  auto_accept: s.auto_accept,
  auto_map: s.auto_map,
  deny: s.deny_subnets.join("\n"),
})

const prefixes = (text: string) => text.split(/[\s,]+/).filter(Boolean)

/** The PATCH for the edits that differ from what is saved. */
function patchOf(edits: Partial<Draft>, saved: Draft) {
  const { ssh_key, ssh_password, winrm, deny, ...rest } = changedOnly(
    edits,
    saved
  ) as Partial<Draft>
  const transports = Object.fromEntries(
    Object.entries({ ssh_key, ssh_password, winrm }).filter(
      ([, v]) => v !== undefined
    )
  )
  return {
    ...(Object.keys(transports).length > 0 ? { transports } : {}),
    ...rest,
    ...(deny !== undefined &&
    prefixes(deny).join() !== prefixes(saved.deny).join()
      ? { deny_subnets: prefixes(deny) }
      : {}),
  }
}

const ADMINS_ONLY = "Only tenant administrators can change this."

function TenantSettings({
  settings: s,
  draft,
  set,
  denyError,
}: {
  settings: DiscoverySettings
  draft: Draft
  set: (edit: Partial<Draft>) => void
  denyError?: string
}) {
  const off = !s.can_change
  const why = off ? ADMINS_ONLY : undefined
  return (
    <>
      <div className="space-y-1.5 border-t border-border pt-2">
        <SwitchRow
          label="SSH key login"
          info={TRANSPORT_INFO.ssh_key}
          checked={draft.ssh_key}
          disabled={off}
          reason={why}
          onChange={(v) => set({ ssh_key: v })}
        />
        <SwitchRow
          label="SSH password login"
          info={TRANSPORT_INFO.ssh_password}
          checked={draft.ssh_password}
          disabled={off}
          reason={why}
          onChange={(v) => set({ ssh_password: v })}
        />
        <SwitchRow
          label="WinRM over HTTPS"
          info={TRANSPORT_INFO.winrm}
          checked={draft.winrm && s.winrm.available}
          disabled={off || !s.winrm.available}
          reason={s.winrm.available ? why : s.winrm.reason}
          badge={
            !s.winrm.available ? (
              <Badge variant="secondary">{s.winrm.label}</Badge>
            ) : undefined
          }
          onChange={(v) => set({ winrm: v })}
        />
      </div>
      <div className="space-y-1.5 border-t border-border pt-2">
        <SwitchRow
          label="nmap"
          info={
            <>
              Uses nmap to recognize services better. Install nmap on the
              Danbyte server first. If Danbyte does not find it, set{" "}
              <code className="font-mono">NMAP_BINARY</code>. Only connect
              scans, without scripts.
            </>
          }
          checked={draft.nmap}
          disabled={off || !s.nmap.available}
          reason={s.nmap.available ? why : s.nmap.reason}
          badge={
            <Badge
              variant={s.nmap.available ? "secondary" : "warning"}
              className="font-mono"
            >
              {s.nmap.label}
            </Badge>
          }
          onChange={(v) => set({ nmap: v })}
        />
      </div>
      <div className="space-y-2 border-t border-border pt-2">
        {/* What profiles accept without a person, unless they have their own
          setting. */}
        <FormSelect
          label="Accept findings automatically"
          value={draft.auto_accept}
          onChange={(v) => v && set({ auto_accept: v as Draft["auto_accept"] })}
          options={AUTO_ACCEPT_OPTIONS}
          disabled={off}
          hint={AUTO_ACCEPT_MEANS[draft.auto_accept]}
          info={`${AUTO_ACCEPT_INFO} For profiles without a setting of their own. After a wider choice, authorise each profile again.`}
        />
        {draft.auto_accept !== "off" && (
          <FormSelect
            label="Map software to its product"
            value={draft.auto_map}
            onChange={(v) => v && set({ auto_map: v as Draft["auto_map"] })}
            options={AUTO_MAP_OPTIONS}
            disabled={off}
            info={AUTO_MAP_INFO}
          />
        )}
      </div>
      <div className="border-t border-border pt-2">
        <FormTextarea
          label="Never scan these prefixes"
          rows={4}
          value={draft.deny}
          onChange={(v) => set({ deny: v })}
          placeholder="10.20.0.0/16"
          hint={off ? "read-only" : undefined}
          error={denyError}
          info="One prefix per line, in any VRF. The prefixes excluded from monitoring are never scanned either."
        />
      </div>
    </>
  )
}

const ABOUT = (
  <>
    How Danbyte may read hosts.{" "}
    <Link to="/discovery" className="link">
      A profile
    </Link>{" "}
    decides what is read, from which hosts and when.
  </>
)

/** Host discovery, for one status answer. The deployment row always shows, so
 *  a deployment admin can switch it while the tenant switch is still off. */
export function HostDiscoveryForm({ status }: { status: DiscoveryStatus }) {
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [all, setAll] = useState<boolean | null>(null)
  const [edits, setEdits] = useState<Partial<Draft>>({})
  const q = useQuery({
    queryKey: ["discovery", "settings"],
    queryFn: () => api<DiscoverySettings>("/api/discovery/settings/"),
    enabled: status.active,
  })
  const settings = status.active ? q.data : undefined
  const saved = settings && draftOf(settings)
  const patch = saved ? patchOf(edits, saved) : {}
  const allTenants = all ?? status.deployment.enabled
  const allChanged = allTenants !== status.deployment.enabled
  const save = useMutation({
    mutationFn: async () => {
      // The tenant's settings first: they are there only while Discovery is
      // on. What was saved is no longer an edit when the second one fails.
      if (Object.keys(patch).length > 0) {
        const d = await api<DiscoverySettings>("/api/discovery/settings/", {
          method: "PATCH",
          body: JSON.stringify(patch),
        })
        qc.setQueryData(["discovery", "settings"], d)
        setEdits({})
        void qc.invalidateQueries({ queryKey: ["discovery", "profiles"] })
        void qc.invalidateQueries({ queryKey: ["discovery", "profile"] })
      }
      if (allChanged) {
        const s = await api<DiscoveryStatus>("/api/discovery/deployment/", {
          method: "PATCH",
          body: JSON.stringify({ enabled: allTenants }),
        })
        qc.setQueryData(["discovery", "status"], s)
        setAll(null)
      }
    },
    onSuccess: () => {
      reset()
      toast.success("Saved")
    },
    onError: (err) => {
      if (handleApiError(err) !== null) apiErrorToast(err)
    },
  })
  return (
    <SettingsCard
      title="Host discovery"
      description={ABOUT}
      dirty={allChanged || Object.keys(patch).length > 0}
      saving={save.isPending}
      onSave={() => save.mutate()}
    >
      <div className="space-y-2">
        <DeploymentRow status={status} value={allTenants} onChange={setAll} />
        <TenantRow status={status} />
        {!status.active ? (
          <p className="border-t border-border pt-2 text-xs text-muted-foreground">
            {status.deployment_enabled
              ? "Off for this tenant."
              : "Off for all tenants."}
          </p>
        ) : settings && saved ? (
          <WriteGate writes="PATCH /api/discovery/settings/" className="block">
            <div className="space-y-2">
              <TenantSettings
                settings={settings}
                draft={{ ...saved, ...edits }}
                set={(edit) => setEdits((e) => ({ ...e, ...edit }))}
                denyError={fieldErrors.deny_subnets}
              />
            </div>
          </WriteGate>
        ) : q.error ? (
          <QueryError error={q.error} />
        ) : (
          <Loading />
        )}
      </div>
    </SettingsCard>
  )
}

export function HostDiscoveryCard() {
  const status = useDiscoveryStatus()
  if (status.data?.deployment) return <HostDiscoveryForm status={status.data} />
  return (
    <SettingsCard title="Host discovery" description={ABOUT}>
      {status.error ? <QueryError error={status.error} /> : <Loading />}
    </SettingsCard>
  )
}
