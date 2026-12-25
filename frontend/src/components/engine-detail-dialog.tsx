import { useEffect, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { MonitoringEngine, MonitoringEngineStats } from "@/lib/api"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Badge } from "@/components/ui/badge"
import { OutpostRootBadge } from "@/components/outpost-root-badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Field,
  FormCheckbox,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"

const STATUS_TONE: Record<string, string> = {
  up: "text-emerald-600 dark:text-emerald-400",
  degraded: "text-amber-600 dark:text-amber-400",
  down: "text-red-600 dark:text-red-400",
  unknown: "text-muted-foreground",
  skipped: "text-muted-foreground",
}

/** Detail + edit for one Outpost: connection settings and live stats. */
export function EngineDetailDialog({
  engine,
  onClose,
}: {
  engine: MonitoringEngine | null
  onClose: () => void
}) {
  const qc = useQueryClient()
  const { canManage } = useMe()
  const { formatDateTime } = useDateFormat()
  const open = !!engine
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [poll, setPoll] = useState("15")
  const [sshHost, setSshHost] = useState("")
  const [sshPort, setSshPort] = useState("22")
  const [sshUser, setSshUser] = useState("")
  const [sshKey, setSshKey] = useState("")
  const [sshHostKey, setSshHostKey] = useState("")
  const [autoUpdate, setAutoUpdate] = useState(false)
  const [dnsLocal, setDnsLocal] = useState(false)
  const [dnsResolvers, setDnsResolvers] = useState("")
  const isSsh = engine?.transport === "ssh"

  useEffect(() => {
    if (engine) {
      setName(engine.name)
      setDescription(engine.description)
      setPoll(String(engine.poll_interval_seconds))
      setSshHost(engine.ssh_host)
      setSshPort(String(engine.ssh_port))
      setSshUser(engine.ssh_user)
      setSshKey("")
      setSshHostKey(engine.ssh_host_key)
      setAutoUpdate(engine.auto_update)
      setDnsLocal(engine.dns_resolve_locally)
      setDnsResolvers((engine.dns_resolvers ?? []).join(", "))
    }
  }, [engine])

  const stats = useQuery({
    queryKey: ["engine-stats", engine?.id],
    queryFn: () =>
      api<MonitoringEngineStats>(
        `/api/monitoring/engines/${engine!.id}/stats/`
      ),
    enabled: open,
  })

  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = {
        name: name.trim(),
        description: description.trim(),
        poll_interval_seconds: Number(poll) || 15,
        auto_update: autoUpdate,
        dns_resolve_locally: dnsLocal,
        dns_resolvers: dnsResolvers
          .split(",")
          .map((x) => x.trim())
          .filter(Boolean),
      }
      if (isSsh) {
        body.ssh_host = sshHost.trim()
        body.ssh_port = Number(sshPort) || 22
        body.ssh_user = sshUser.trim()
        body.ssh_host_key = sshHostKey.trim()
        // Only send the key if the user entered one (blank = keep existing).
        if (sshKey.trim()) body.ssh_credential = { private_key: sshKey }
      }
      return api<MonitoringEngine>(`/api/monitoring/engines/${engine!.id}/`, {
        method: "PATCH",
        body: JSON.stringify(body),
      })
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["monitoring-engines"] })
      reset()
      toast.success("Outpost updated")
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {engine?.name}
            <Badge variant="outline" className="text-[10px]">
              {engine?.transport === "ssh" ? "SSH" : "HTTPS"}
            </Badge>
            <OutpostRootBadge engine={engine} />
          </DialogTitle>
        </DialogHeader>

        {/* Live facts */}
        <div className="grid grid-cols-2 gap-3 text-[13px] sm:grid-cols-4">
          <Fact label="Checks" value={stats.data?.total_checks ?? "-"} />
          <Fact
            label="Last seen"
            value={
              engine?.last_seen_at
                ? formatDateTime(engine.last_seen_at)
                : "never"
            }
          />
          <Fact label="Version" value={engine?.agent_version || "-"} mono />
          <Fact
            label="Host"
            value={engine?.agent_hostname || engine?.agent_ip || "-"}
            mono
          />
        </div>

        {/* Never-connected warning: checks are assigned but nothing runs them. */}
        {!engine?.is_local &&
          !engine?.last_seen_at &&
          (stats.data?.total_checks ?? 0) > 0 && (
            <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-[12px] text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
              <b>{stats.data?.total_checks} checks are assigned</b> to this
              Outpost, but it has <b>never connected</b> - so they aren&apos;t
              running. Install the agent on a host at the site, or set the
              default engine back to <b>Local</b>.
            </div>
          )}

        {/* Status breakdown */}
        {stats.data && Object.keys(stats.data.by_status).length > 0 && (
          <div className="flex flex-wrap gap-3 rounded-md border border-border bg-muted/20 px-3 py-2 text-[13px]">
            {Object.entries(stats.data.by_status).map(([s, n]) => (
              <span key={s} className={STATUS_TONE[s] ?? ""}>
                <span className="num font-medium tabular-nums">{n}</span> {s}
              </span>
            ))}
          </div>
        )}

        {/* Assigned scope */}
        <div className="text-[13px]">
          <span className="text-muted-foreground">Monitors: </span>
          {stats.data?.is_default ? (
            <span>
              <Badge variant="secondary" className="text-[10px]">
                tenant default
              </Badge>{" "}
              <span className="text-muted-foreground">
                every target without a more specific engine
                {stats.data.total_checks > 0 &&
                  ` (${stats.data.total_checks} checks)`}
              </span>
            </span>
          ) : (stats.data?.sites.length ?? 0) +
              (stats.data?.locations.length ?? 0) ===
            0 ? (
            <span className="text-muted-foreground">
              nothing yet - assign it on a site or location form
            </span>
          ) : (
            <span className="inline-flex flex-wrap gap-1">
              {stats.data?.sites.map((s) => (
                <Badge key={s.id} variant="secondary" className="text-[10px]">
                  site · {s.name}
                </Badge>
              ))}
              {stats.data?.locations.map((l) => (
                <Badge key={l.id} variant="secondary" className="text-[10px]">
                  location · {l.name}
                </Badge>
              ))}
            </span>
          )}
        </div>

        {/* Recent activity */}
        {stats.data && stats.data.recent.length > 0 && (
          <div className="max-h-40 overflow-auto rounded-md border border-border">
            <table className="w-full text-left text-[12px]">
              <tbody className="divide-y divide-border">
                {stats.data.recent.map((r, i) => (
                  <tr key={i}>
                    <td className="px-2 py-1 font-mono">{r.ip}</td>
                    <td className="px-2 py-1">
                      <span className="text-muted-foreground">
                        {r.from_status}
                      </span>{" "}
                      →{" "}
                      <span className={STATUS_TONE[r.to_status] ?? ""}>
                        {r.to_status}
                      </span>
                    </td>
                    <td className="px-2 py-1 text-right text-muted-foreground">
                      {formatDateTime(r.at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Edit connection - tenant admins only, as the server enforces. */}
        {canManage && (
          <div className="grid gap-2 border-t border-border pt-3">
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1 text-[11px] text-muted-foreground">
                Name
                <Input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="h-8 text-sm"
                />
              </label>
              <label className="space-y-1 text-[11px] text-muted-foreground">
                Poll interval (s)
                <Input
                  type="number"
                  min={5}
                  value={poll}
                  onChange={(e) => setPoll(e.target.value)}
                  className="h-8 text-sm"
                />
              </label>
            </div>
            <label className="space-y-1 text-[11px] text-muted-foreground">
              Description
              <Input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="h-8 text-sm"
              />
            </label>

            <FormCheckbox
              label={
                <>
                  Auto-update to the golden release{" "}
                  <span className="text-[11px] text-muted-foreground">
                    - the agent self-updates to the default version in Outpost
                    versions
                  </span>
                </>
              }
              checked={autoUpdate}
              onChange={setAutoUpdate}
              className="text-[13px]"
            />

            <div className="space-y-2 rounded-md border border-border bg-muted/20 p-2">
              <FormCheckbox
                label={
                  <>
                    Resolve reverse DNS here{" "}
                    <span className="text-[11px] text-muted-foreground">
                      - this Outpost looks up PTR records itself
                    </span>
                  </>
                }
                hint="PTR is the one lookup whose answer depends on where you ask from. An Outpost can often see its own site's DNS when the Danbyte server cannot. Off means the server resolves, as before."
                checked={dnsLocal}
                onChange={setDnsLocal}
                className="text-[13px]"
              />
              {dnsLocal && (
                <FormText
                  label="Nameservers"
                  info="IP addresses, comma separated, asked in this order. Leave empty to use the Outpost machine's own resolver, which is usually already right for its site. Needs an agent new enough to report lookups back; older ones are ignored and the server keeps resolving."
                  value={dnsResolvers}
                  onChange={setDnsResolvers}
                  placeholder="10.20.0.5, 10.20.0.6"
                />
              )}
            </div>

            {isSsh && (
              <div className="space-y-2 rounded-md border border-border bg-muted/20 p-2">
                <div className="flex items-center gap-2 text-[11px]">
                  <span className="font-medium">SSH connection</span>
                  <span className="text-muted-foreground">
                    Danbyte dials in to run the checks
                  </span>
                  {engine.ssh_configured ? (
                    <Badge variant="secondary" className="ml-auto text-[10px]">
                      configured
                    </Badge>
                  ) : (
                    <Badge
                      variant="destructive"
                      className="ml-auto text-[10px]"
                    >
                      not configured
                    </Badge>
                  )}
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <label className="col-span-2 space-y-1 text-[11px] text-muted-foreground">
                    Host
                    <Input
                      value={sshHost}
                      onChange={(e) => setSshHost(e.target.value)}
                      placeholder="10.9.0.5"
                      className="h-8 font-mono text-sm"
                    />
                  </label>
                  <label className="space-y-1 text-[11px] text-muted-foreground">
                    Port
                    <Input
                      type="number"
                      value={sshPort}
                      onChange={(e) => setSshPort(e.target.value)}
                      className="h-8 text-sm"
                    />
                  </label>
                </div>
                <label className="space-y-1 text-[11px] text-muted-foreground">
                  User
                  <Input
                    value={sshUser}
                    onChange={(e) => setSshUser(e.target.value)}
                    placeholder="danbyte"
                    className="h-8 font-mono text-sm"
                  />
                </label>
                <Field
                  label="Private key"
                  hint={engine.ssh_configured ? "Blank keeps it." : undefined}
                  error={fieldErrors.ssh_credential}
                >
                  <textarea
                    value={sshKey}
                    onChange={(e) => setSshKey(e.target.value)}
                    placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
                    rows={3}
                    className="w-full rounded-md border border-border bg-background p-2 font-mono text-[11px]"
                  />
                </Field>
                <label className="space-y-1 text-[11px] text-muted-foreground">
                  Host key - pins the server (blank = trust on first use)
                  <textarea
                    value={sshHostKey}
                    onChange={(e) => setSshHostKey(e.target.value)}
                    placeholder="ssh-ed25519 AAAAC3Nz…  (from: ssh-keyscan -t ed25519 host)"
                    rows={2}
                    className="w-full rounded-md border border-border bg-background p-2 font-mono text-[11px]"
                  />
                </label>
                {engine.ssh_host && (
                  <HardenSshOutpost key={engine.id} engineId={engine.id} />
                )}
              </div>
            )}

            <div className="flex justify-end">
              <Button
                writes="PATCH /api/monitoring/engines/{}/"
                size="sm"
                className="h-8 text-xs"
                disabled={save.isPending}
                onClick={() => save.mutate()}
              >
                Save changes
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** The command that hardens an Outpost which Danbyte reaches over SSH. Danbyte's
 * own address goes into it: without that the Outpost would be cut off. */
function HardenSshOutpost({ engineId }: { engineId: string }) {
  const [on, setOn] = useState(false)
  const [typed, setTyped] = useState<string | null>(null)
  const found = useQuery({
    queryKey: ["engine-own-address", engineId],
    queryFn: () =>
      api<{ address: string }>(
        `/api/monitoring/engines/${engineId}/own-address/`
      ),
    enabled: on,
  })
  const address = (typed ?? found.data?.address ?? "").trim()
  const valid = /^[0-9a-fA-F:.]+(\/\d{1,3})?$/.test(address)
  const url = window.location.origin
  const k = /^https?:\/\/(\d{1,3}\.){3}\d{1,3}(:|\/|$)/.test(url) ? "k" : ""
  const command = `curl -${k}fsSL ${url}/api/outpost/harden.sh | sudo sh -s -- --danbyte=${address}`
  return (
    <div className="space-y-2 border-t border-border pt-2">
      <FormCheckbox
        label="Harden this machine"
        hint="Closes all ports but SSH. It asks who may use SSH."
        checked={on}
        onChange={setOn}
        className="text-[13px]"
      />
      {on && (
        <>
          <FormText
            label="Address of Danbyte"
            info="The address that the Outpost sees when Danbyte connects. Change it if there is NAT between them."
            value={typed ?? found.data?.address ?? ""}
            onChange={setTyped}
            placeholder={found.isPending ? "Loading…" : "10.0.0.5"}
            required
          />
          {valid && (
            <div className="flex items-start gap-2">
              <code className="flex-1 rounded-md border border-border bg-background p-2 font-mono text-[11px] break-all">
                {command}
              </code>
              <Button
                size="sm"
                variant="outline"
                className="h-8 shrink-0 text-xs"
                onClick={() => {
                  void navigator.clipboard.writeText(command)
                  toast.success("Copied")
                }}
              >
                Copy
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  )
}

function Fact({
  label,
  value,
  mono,
}: {
  label: string
  value: React.ReactNode
  mono?: boolean
}) {
  return (
    <div className="rounded-md border border-border bg-card px-2 py-1.5">
      <div className="text-[10px] text-muted-foreground uppercase">{label}</div>
      <div className={"truncate text-[13px] " + (mono ? "font-mono" : "")}>
        {value}
      </div>
    </div>
  )
}
