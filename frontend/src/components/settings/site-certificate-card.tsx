import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { ChevronDown } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { Issuer, Paginated } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { isLetsEncryptDirectory } from "@/lib/certificate-objects"
import { useDateFormat } from "@/lib/datetime"
import { toSetting } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { InfoTip } from "@/components/ui/info-tip"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { KvTable, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { SettingsCard } from "@/components/settings/settings-card"
import { answersFor } from "@/lib/allowed-hosts"

/** What `/api/system/site-certificate/` answers. */
export interface SiteCertificateStatus {
  host: string
  served: {
    subject: string
    cn: string
    issuer: string
    names: string[]
    not_before: string
    not_after: string
    days_left: number
    self_signed: boolean
    key: string
    fingerprint: string
    tls_version: string
  } | null
  secret_store: boolean
  source: "none" | "upload" | "self-signed" | "acme"
  auto_renew: boolean
  names: string[]
  dropped_sha256: string
  dropped_at: string | null
  dropped_reason: string
  /** ALLOWED_HOSTS as Django sees it - the names the site answers for. */
  allowed_hosts: string[]
  apply: {
    unit_installed: boolean
    /** The app can write the drop folder (an installer's umask can leave it root-only). */
    writable: boolean
    drop_dir: string
    pending: boolean
    applied: {
      outcome: "applied" | "failed"
      detail: string
      sha256: string
      at: string
    } | null
  }
  acme: {
    issuer: { id: string; name: string } | null
    request_id: string
    order: {
      id: string
      status: string
      error: string
      challenge_type: string
      created_at: string
      identifiers: string[]
    } | null
  } | null
  /** Whether this tenant alerts before the certificate expires. */
  watch: {
    on: boolean
    alerts_enabled: boolean
    /** Days before: a warning, then critical. */
    days: [number, number]
    tenant: string
  } | null
}

const KEY = ["site-certificate"]

function expiryVariant(days: number): "success" | "warning" | "destructive" {
  if (days < 7) return "destructive"
  if (days < 30) return "warning"
  return "success"
}

/**
 * The certificate Danbyte itself is served on (#126). The app never touches
 * nginx: it drops a pair in a folder it owns and the root path unit the
 * installer set up applies it, so the card shows two truths side by side -
 * what :443 presents right now, and what was last dropped and whether the
 * host took it.
 */
export function SiteCertificateCard() {
  const { me } = useMe()
  const qc = useQueryClient()
  const { formatDateTime } = useDateFormat()
  const q = useQuery({
    queryKey: KEY,
    queryFn: () => api<SiteCertificateStatus>("/api/system/site-certificate/"),
    enabled: !!me.is_superuser,
    refetchInterval: (query) =>
      query.state.data?.apply.pending ||
      query.state.data?.acme?.order?.status === "pending" ||
      query.state.data?.acme?.order?.status === "processing"
        ? 3000
        : false,
  })
  const [dialog, setDialog] = useState<
    "upload" | "self-signed" | "acme" | null
  >(null)
  const [details, setDetails] = useState(false)
  const refresh = () => qc.invalidateQueries({ queryKey: KEY })

  const autoRenew = useMutation({
    mutationFn: (on: boolean) =>
      api("/api/system/site-certificate/", {
        method: "PATCH",
        body: JSON.stringify({ auto_renew: on }),
      }),
    onSuccess: refresh,
    onError: (e) => apiErrorToast(e),
  })
  const watch = useMutation({
    mutationFn: (on: boolean) =>
      api("/api/system/site-certificate/watch/", {
        method: "POST",
        body: JSON.stringify({ on }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["watched-endpoints"] })
      return refresh()
    },
    onError: (e) => apiErrorToast(e),
  })

  if (!me.is_superuser) {
    return (
      <SettingsCard title="Site certificate">
        <p className="text-sm text-muted-foreground">
          Only superusers can change this certificate.
        </p>
      </SettingsCard>
    )
  }
  const d = q.data
  if (!d) {
    return (
      <SettingsCard title="Site certificate">
        <p className="text-sm text-muted-foreground">Loading…</p>
      </SettingsCard>
    )
  }
  const s = d.served
  const a = d.apply
  const applied = a.applied
  const appliedMatches = applied?.sha256 === d.dropped_sha256
  const names = s?.names.map((n) => n.split(":", 2)[1]) ?? []

  // Where the served certificate comes from, in words.
  const kind = !s
    ? null
    : d.source === "acme" && !s.self_signed
      ? `From ${d.acme?.issuer?.name ?? s.issuer}`
      : s.self_signed
        ? "Self-signed"
        : d.source === "upload"
          ? "Uploaded"
          : "Installed on the server by hand"

  const state = !a.writable ? (
    <Badge variant="destructive">folder is read-only</Badge>
  ) : !a.unit_installed ? (
    <Badge variant="warning">not set up</Badge>
  ) : a.pending ? (
    <Badge variant="warning">waiting for the server</Badge>
  ) : applied && d.dropped_sha256 ? (
    applied.outcome !== "applied" ? (
      <Badge variant="destructive">installation failed</Badge>
    ) : appliedMatches ? null : (
      <Badge variant="destructive">older certificate installed</Badge>
    )
  ) : null

  // Only what somebody has to act on, or is waiting for.
  const order = d.acme?.order
  const problem = !a.writable ? (
    <>
      Danbyte can't write to <code>{a.drop_dir}</code>. Run on the server:{" "}
      <code>chown -R danbyte:danbyte {a.drop_dir}</code>
    </>
  ) : !a.unit_installed ? (
    <>
      The server can't install certificates by itself yet. Run{" "}
      <code>sudo ./install.sh --host-only</code> once, from the unpacked release
      bundle. Until then, install a new certificate with{" "}
      <code>danbyte tls install deploy/nginx/certs/</code>.
    </>
  ) : order?.error ? (
    <span className="break-words whitespace-pre-line text-destructive">
      {order.error}
    </span>
  ) : applied?.outcome === "failed" && !a.pending ? (
    <span className="text-destructive">{applied.detail}</span>
  ) : null

  const rows: KvRow[] = [
    ...(s
      ? [
          { label: "Type", value: kind },
          { label: "Names", value: mono(names.join(", ")) },
          { label: "Expires", value: formatDateTime(s.not_after) },
          {
            label: "Renews by itself",
            value: s.self_signed ? (
              <span className="flex items-center gap-2">
                <Switch
                  aria-label="Renews by itself"
                  writes="PATCH /api/system/site-certificate/"
                  checked={d.auto_renew}
                  onCheckedChange={(on) => autoRenew.mutate(on)}
                />
                <InfoTip>
                  Danbyte makes a new one for the same names when fewer than 30
                  days are left.
                </InfoTip>
              </span>
            ) : d.source === "acme" ? (
              "Yes"
            ) : (
              "No"
            ),
          },
        ]
      : [
          {
            label: "Certificate",
            value: `No answer on port 443 of ${d.host}.`,
          },
        ]),
    ...(d.watch
      ? [
          {
            label: "Expiry alert",
            value: (
              <WatchSwitch
                watch={d.watch}
                pending={watch.isPending}
                onChange={(on) => watch.mutate(on)}
              />
            ),
          },
        ]
      : []),
    ...(state ? [{ label: "Installation", value: state }] : []),
    ...(order && order.status !== "valid"
      ? [
          {
            label: "Order",
            value: `${order.identifiers.join(", ")}: ${order.status} (${order.challenge_type})`,
          },
        ]
      : []),
    ...(s && details
      ? [
          { label: "Subject", value: mono(s.subject) },
          ...(s.self_signed
            ? []
            : [{ label: "Issuer", value: mono(s.issuer) }]),
          { label: "Valid from", value: formatDateTime(s.not_before) },
          { label: "Key", value: mono(s.key) },
          { label: "TLS", value: mono(s.tls_version) },
          {
            label: "SHA-256",
            value: (
              <span className="font-mono text-[11px] break-all whitespace-normal">
                {s.fingerprint}
              </span>
            ),
            copy: s.fingerprint,
          },
          ...(d.dropped_at
            ? [
                {
                  label: "Last replaced",
                  value: `${formatDateTime(d.dropped_at)} (${d.dropped_reason})`,
                },
              ]
            : []),
        ]
      : []),
  ]

  return (
    <SettingsCard
      title="Site certificate"
      badge={
        s ? (
          <Badge variant={expiryVariant(s.days_left)}>
            {s.days_left < 0
              ? `expired ${-s.days_left}d ago`
              : `${s.days_left} days left`}
          </Badge>
        ) : (
          <Badge variant="destructive">No certificate on port 443</Badge>
        )
      }
      description="The TLS certificate of the Danbyte website."
      layout="flush"
    >
      <KvTable inset rows={rows} />

      {problem && (
        <div className="border-t border-border px-4 py-3 text-[13px]">
          {problem}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t border-border px-4 py-3">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              writes="POST /api/system/site-certificate/upload/"
              size="sm"
              variant="outline"
            >
              Replace certificate
              <ChevronDown className="h-3.5 w-3.5" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-max">
            <DropdownMenuItem onSelect={() => setDialog("acme")}>
              Get from Let's Encrypt or another CA
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => setDialog("upload")}>
              Upload certificate
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => setDialog("self-signed")}>
              New self-signed certificate
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        {s && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            aria-expanded={details}
            onClick={() => setDetails(!details)}
          >
            {details ? "Hide details" : "Details"}
          </Button>
        )}
      </div>

      {dialog === "upload" && (
        <UploadDialog onClose={() => setDialog(null)} onDone={refresh} />
      )}
      {dialog === "self-signed" && (
        <SelfSignedDialog
          names={s?.names.map((n) => n.split(":", 2)[1]) ?? [d.host]}
          host={d.host}
          onClose={() => setDialog(null)}
          onDone={refresh}
        />
      )}
      {dialog === "acme" && (
        <AcmeDialog
          host={d.host}
          allowedHosts={d.allowed_hosts}
          email={me.email ?? ""}
          secretStore={d.secret_store}
          onClose={() => setDialog(null)}
          onDone={refresh}
        />
      )}
    </SettingsCard>
  )
}

function WatchSwitch({
  watch: w,
  pending,
  onChange,
}: {
  watch: NonNullable<SiteCertificateStatus["watch"]>
  pending: boolean
  onChange: (on: boolean) => void
}) {
  return (
    <span className="flex flex-wrap items-center gap-2">
      <Switch
        aria-label="Expiry alert"
        writes="POST /api/system/site-certificate/watch/"
        checked={w.on}
        disabled={pending}
        onCheckedChange={onChange}
      />
      <InfoTip>
        Danbyte checks the certificate every day, and alerts in tenant{" "}
        {w.tenant}. It is one of the watched endpoints there.
      </InfoTip>
      {w.on &&
        (w.alerts_enabled ? (
          <Link to="/watched-endpoints" className="link">
            {w.days[0]} and {w.days[1]} days before
          </Link>
        ) : (
          <>
            <Badge variant="warning">off for {w.tenant}</Badge>
            <Link {...toSetting("monitoring.certificates")} className="link">
              Certificate alerts
            </Link>
          </>
        ))}
    </span>
  )
}

function UploadDialog({
  onClose,
  onDone,
}: {
  onClose: () => void
  onDone: () => void
}) {
  const [cert, setCert] = useState("")
  const [key, setKey] = useState("")
  const [chain, setChain] = useState("")
  const m = useMutation({
    mutationFn: () =>
      api("/api/system/site-certificate/upload/", {
        method: "POST",
        body: JSON.stringify({ cert, key, chain }),
      }),
    onSuccess: () => {
      toast.success("Certificate saved. The server installs it now.")
      onDone()
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Upload certificate</DialogTitle>
          <DialogDescription>As PEM text.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3">
          <PemField label="Certificate" value={cert} onChange={setCert} />
          <PemField label="Private key" value={key} onChange={setKey} />
          <PemField
            label="Certificate chain"
            hint="optional"
            value={chain}
            onChange={setChain}
          />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            writes="POST /api/system/site-certificate/upload/"
            onClick={() => m.mutate()}
            disabled={m.isPending || !cert.trim() || !key.trim()}
          >
            {m.isPending ? "Checking…" : "Install"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function PemField({
  label,
  hint,
  value,
  onChange,
}: {
  label: string
  hint?: string
  value: string
  onChange: (v: string) => void
}) {
  const id = `pem-${label.toLowerCase().replace(/\s+/g, "-")}`
  return (
    <div className="grid gap-1">
      <div className="flex items-center gap-2">
        <Label htmlFor={id}>{label}</Label>
        {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
        <input
          aria-label={`${label} file`}
          type="file"
          className="ml-auto text-xs"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (!f) return
            void f.text().then(onChange)
          }}
        />
      </div>
      <Textarea
        id={id}
        rows={4}
        className="font-mono text-xs"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="-----BEGIN …-----"
      />
    </div>
  )
}

function SelfSignedDialog({
  names,
  host,
  onClose,
  onDone,
}: {
  names: string[]
  host: string
  onClose: () => void
  onDone: () => void
}) {
  const initial = names.includes(host) ? names : [...names, host]
  const [text, setText] = useState(initial.join(", "))
  const m = useMutation({
    mutationFn: () =>
      api("/api/system/site-certificate/self-signed/", {
        method: "POST",
        body: JSON.stringify({
          names: text
            .split(/[\s,]+/)
            .map((n) => n.trim())
            .filter(Boolean),
        }),
      }),
    onSuccess: () => {
      toast.success("Certificate saved. The server installs it now.")
      onDone()
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New self-signed certificate</DialogTitle>
          <DialogDescription>
            All names of this website, separated with commas. Browsers show a
            warning until users trust the new certificate.
          </DialogDescription>
        </DialogHeader>
        <Input
          aria-label="Names"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            writes="POST /api/system/site-certificate/self-signed/"
            onClick={() => m.mutate()}
            disabled={m.isPending || !text.trim()}
          >
            {m.isPending ? "Creating…" : "Create"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function AcmeDialog({
  host,
  allowedHosts,
  email: initialEmail,
  secretStore,
  onClose,
  onDone,
}: {
  host: string
  allowedHosts: string[]
  email: string
  secretStore: boolean
  onClose: () => void
  onDone: () => void
}) {
  const issuers = useQuery({
    queryKey: ["issuers", "site-certificate"],
    queryFn: () =>
      api<Paginated<Issuer>>("/api/monitoring/issuers/?page_size=100"),
  })
  const rows = (issuers.data?.results ?? []).filter((i) => i.enabled)
  const LE = "letsencrypt"
  const [issuer, setIssuer] = useState<string>(LE)
  const [email, setEmail] = useState(initialEmail)
  const [challenge, setChallenge] = useState<"http-01" | "dns-01">("http-01")
  const [text, setText] = useState(host)
  const chosen = rows.find((i) => i.id === issuer)
  const isLE = issuer === LE
  const hostIsIp = /^[0-9.]+$|:/.test(host)
  const unanswered = text
    .split(/[\s,]+/)
    .map((n) => n.trim())
    .filter((n) => n && !answersFor(n, allowedHosts))
  const m = useMutation({
    mutationFn: () =>
      api("/api/system/site-certificate/acme/", {
        method: "POST",
        body: JSON.stringify({
          ...(isLE ? { letsencrypt: true, email } : { issuer }),
          challenge_type: challenge,
          names: text
            .split(/[\s,]+/)
            .map((n) => n.trim())
            .filter(Boolean),
        }),
      }),
    onSuccess: () => {
      toast.success(
        "Certificate ordered. The server installs it when it arrives."
      )
      onDone()
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            Get a certificate from Let's Encrypt or another CA
          </DialogTitle>
          <DialogDescription>
            Danbyte renews it by itself. Add other CAs under Certificates →
            Issuers.
          </DialogDescription>
        </DialogHeader>
        {!secretStore && (
          <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm">
            Set up a secret store first, under Settings → Security. The private
            key is saved there.
          </p>
        )}
        <div className="grid gap-3">
          <div className="grid gap-1">
            <Label>Issuer</Label>
            <Combobox
              aria-label="Issuer"
              value={issuer}
              onChange={(v) => v && setIssuer(v)}
              options={[
                { value: LE, label: "Let's Encrypt" },
                ...rows
                  .filter((i) => !isLetsEncryptDirectory(i.directory_url))
                  .map((i) => ({ value: i.id, label: i.name })),
              ]}
              searchPlaceholder="Search issuers…"
              emptyText="No issuers."
            />
          </div>
          {isLE && (
            <div className="grid gap-1">
              <Label className="flex items-center gap-2">
                Account email
                <InfoTip>Let's Encrypt sends warnings to this address.</InfoTip>
              </Label>
              <Input
                aria-label="Account email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
          )}
          <div className="grid gap-1">
            <Label className="flex items-center gap-2">
              How the CA checks the name{" "}
              <InfoTip>
                HTTP-01: the CA must reach this website on port 80. DNS-01:
                Danbyte adds a DNS record through the DNS provider of the
                issuer. Use it if the CA can't reach this website.
              </InfoTip>
            </Label>
            <Select
              value={challenge}
              onValueChange={(v) => setChallenge(v as "http-01" | "dns-01")}
            >
              <SelectTrigger aria-label="Challenge">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="http-01">HTTP-01, over port 80</SelectItem>
                <SelectItem
                  value="dns-01"
                  disabled={isLE || !chosen?.dns_provider}
                >
                  DNS-01
                  {isLE
                    ? ", needs an issuer with a DNS provider"
                    : chosen && !chosen.dns_provider
                      ? ", this issuer has no DNS provider"
                      : ""}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1">
            <Label>Names</Label>
            <Input
              aria-label="Names"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            {hostIsIp && (
              <p className="text-xs text-muted-foreground">
                Use DNS names. A public CA does not accept IP addresses.
              </p>
            )}
            {unanswered.length > 0 && (
              <p className="text-xs text-muted-foreground">
                Missing in ALLOWED_HOSTS: {unanswered.join(", ")}. Danbyte does
                not open under{" "}
                {unanswered.length === 1 ? "that name" : "those names"} until
                you add it in .env.
              </p>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            writes="POST /api/system/site-certificate/acme/"
            onClick={() => m.mutate()}
            disabled={
              m.isPending ||
              !secretStore ||
              !text.trim() ||
              (isLE && !email.includes("@"))
            }
          >
            {m.isPending ? "Ordering…" : "Order certificate"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
