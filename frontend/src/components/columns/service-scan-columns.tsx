import type { ColumnDef } from "@tanstack/react-table"
import { Link } from "@tanstack/react-router"

import type {
  AcceptedFinding,
  DiscoveryFinding,
  FindingEvidence,
  FindingKind,
  ObservedService,
  ServiceConfidence,
} from "@/lib/api"
import { SortHeader, selectionColumn } from "@/components/data-table"
import { dash } from "@/components/cells/dash"
import { TimeCell } from "@/components/cells/time-ago"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { TruncatedText } from "@/components/ui/truncated-text"

// Service scan (#451 B3): one column factory each for observed services
// (open ports a scan found) and the review queue's findings.

export const CONFIDENCE_LABELS: Record<ServiceConfidence, string> = {
  high: "High",
  medium: "Medium",
  low: "Low",
}

const CONFIDENCE_VARIANT = {
  high: "success",
  medium: "warning",
  low: "secondary",
} as const

export function ConfidenceBadge({ value }: { value: ServiceConfidence }) {
  return (
    <Badge variant={CONFIDENCE_VARIANT[value]}>
      {CONFIDENCE_LABELS[value]}
    </Badge>
  )
}

export const SOURCE_LABELS: Record<ObservedService["source"], string> = {
  danbyte: "Danbyte rule",
  recog: "Recog",
  nmap: "nmap",
  banner: "Banner",
  port: "Port number",
}

export const FINDING_KIND_LABELS: Record<FindingKind, string> = {
  service: "Add service",
  software: "Add software",
  join: "Link to service",
  cpe: "Map to CPE",
  platform: "Set platform",
  application: "Add application",
  link: "Link packages",
  version: "Set software version",
  serial: "Set serial number",
  dns_name: "Set DNS name",
  eol: "Set end-of-life product",
}

/** From the package inventory, not a service scan (#451). */
const INVENTORY_KINDS = new Set<FindingKind>([
  "platform",
  "application",
  "link",
  "version",
  "serial",
  "dns_name",
])

/** Shown with packages instead of an open port. */
function fromInventory(f: DiscoveryFinding): boolean {
  return INVENTORY_KINDS.has(f.kind) || (f.kind === "eol" && !f.evidence.length)
}

/** Where a finding comes from, for the Source column and its filter. */
function findingSource(f: DiscoveryFinding): string {
  if (f.outpost) return "outpost"
  return fromInventory(f) ? "inventory" : (f.evidence.at(0)?.source ?? "")
}

function sourceLabel(source: string): string {
  if (source === "outpost") return "Outpost"
  if (source === "inventory") return "Installed software"
  return labelOf(SOURCE_LABELS, source)
}

function findingLastSeen(f: DiscoveryFinding): string {
  return (
    f.outpost?.last_seen ??
    f.os?.collected_at ??
    f.evidence.reduce((m, e) => (e.last_seen > m ? e.last_seen : m), "")
  )
}

const HOST_KIND_LABELS = {
  device: "Device",
  virtual_machine: "VM",
  ip_address: "Address without device or VM",
  several: "Several hosts",
}

function labelOf<T extends string>(labels: Record<T, string>, v: string) {
  return Object.hasOwn(labels, v) ? labels[v as T] : v
}

function Host({
  device,
  vm,
}: {
  device: { id: string; name: string } | null
  vm: { id: string; name: string } | null
}) {
  if (device)
    return (
      <Link
        to="/devices/$id"
        params={{ id: device.id }}
        className="link font-mono"
      >
        {device.name}
      </Link>
    )
  if (vm)
    return (
      <Link
        to="/virtual-machines/$id"
        params={{ id: vm.id }}
        className="link font-mono"
      >
        {vm.name}
      </Link>
    )
  return dash
}

function HostLink({ host }: { host: NonNullable<DiscoveryFinding["host"]> }) {
  if (host.kind === "ip_address")
    return (
      <Link
        to="/ips/$id"
        params={{ id: host.id }}
        className="link font-mono text-xs"
      >
        {host.name}
      </Link>
    )
  return (
    <span className="text-xs">
      <Host
        device={host.kind === "device" ? host : null}
        vm={host.kind === "virtual_machine" ? host : null}
      />
    </span>
  )
}

const confidenceFacet = <
  T extends { confidence: ServiceConfidence | "" },
>() => ({
  kind: "enum" as const,
  label: "Confidence",
  get: (r: T) => r.confidence,
  formatValue: (v: string) => ({ label: labelOf(CONFIDENCE_LABELS, v) }),
})

function productLabel(o: { product: string; version: string }) {
  return [o.product, o.version].filter(Boolean).join(" ")
}

export function buildObservedServiceColumns(): ColumnDef<
  ObservedService,
  unknown
>[] {
  return [
    {
      id: "address",
      accessorKey: "address",
      header: ({ column }) => <SortHeader column={column} label="Address" />,
      cell: ({ row }) => (
        <Link
          to="/ips/$id"
          params={{ id: row.original.ip_address }}
          className="link font-mono text-xs"
        >
          {row.original.address}
        </Link>
      ),
      meta: { label: "Address" },
    },
    {
      id: "host",
      accessorFn: (o) => o.device?.name ?? o.virtual_machine?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Host" />,
      cell: ({ row }) => (
        <Host device={row.original.device} vm={row.original.virtual_machine} />
      ),
      meta: { label: "Host" },
    },
    {
      id: "port",
      accessorKey: "port",
      header: ({ column }) => <SortHeader column={column} label="Port" />,
      cell: ({ row }) => (
        <span className="num font-mono text-xs whitespace-nowrap">
          {row.original.protocol}/{row.original.port}
        </span>
      ),
      meta: { label: "Port" },
    },
    {
      id: "service",
      accessorKey: "service_name",
      header: ({ column }) => <SortHeader column={column} label="Service" />,
      cell: ({ row }) =>
        row.original.service_name ? (
          <span className="text-sm whitespace-nowrap">
            {row.original.service_name}
          </span>
        ) : (
          dash
        ),
      meta: {
        label: "Service",
        facet: {
          kind: "enum",
          label: "Service",
          get: (o: ObservedService) => o.service_name || "unknown",
          formatValue: (v) => ({ label: v === "unknown" ? "Unknown" : v }),
        },
      },
    },
    {
      id: "product",
      accessorFn: productLabel,
      header: ({ column }) => <SortHeader column={column} label="Product" />,
      cell: ({ row }) => {
        const o = row.original
        const text = productLabel(o)
        if (!text) return dash
        return (
          <span className="inline-flex items-center gap-1 text-sm whitespace-nowrap">
            {text}
            {o.cpe && (
              <InfoTip>
                <span className="font-mono break-all">{o.cpe}</span>
              </InfoTip>
            )}
          </span>
        )
      },
      meta: { label: "Product" },
    },
    {
      id: "confidence",
      accessorKey: "confidence",
      header: ({ column }) => <SortHeader column={column} label="Confidence" />,
      cell: ({ row }) => <ConfidenceBadge value={row.original.confidence} />,
      meta: { label: "Confidence", facet: confidenceFacet<ObservedService>() },
    },
    {
      id: "source",
      accessorKey: "source",
      header: "Source",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="text-sm whitespace-nowrap">
          {labelOf(SOURCE_LABELS, row.original.source)}
        </span>
      ),
      meta: {
        label: "Source",
        facet: {
          kind: "enum",
          label: "Source",
          get: (o: ObservedService) => o.source,
          formatValue: (v) => ({ label: labelOf(SOURCE_LABELS, v) }),
        },
      },
    },
    {
      id: "banner",
      accessorFn: (o) => o.banner || o.http.title || o.tls.subject_cn || "",
      header: "Banner",
      enableSorting: false,
      cell: ({ row }) => {
        const o = row.original
        const text =
          o.banner ||
          [o.http.server, o.http.title].filter(Boolean).join(" · ") ||
          (o.tls.subject_cn ? `TLS ${o.tls.subject_cn}` : "")
        return text ? (
          <span className="line-clamp-1 font-mono text-xs text-muted-foreground">
            {text}
          </span>
        ) : (
          dash
        )
      },
      meta: { label: "Banner" },
    },
    {
      id: "last_seen",
      accessorKey: "last_seen",
      header: ({ column }) => <SortHeader column={column} label="Last seen" />,
      cell: ({ row }) =>
        row.original.gone_at ? (
          <Badge variant="secondary">Closed</Badge>
        ) : (
          <TimeCell iso={row.original.last_seen} />
        ),
      meta: { label: "Last seen" },
    },
  ]
}

function proposalText(f: DiscoveryFinding): string {
  const p = f.proposal
  if (p.value !== undefined) return p.value
  if (f.kind === "service") return p.name ?? ""
  if (f.kind === "eol") {
    const app = p.application?.name ?? ""
    const label = p.product?.label ?? ""
    // nginx for nginx says nothing more.
    return app.toLowerCase() === label.toLowerCase()
      ? label
      : `${app}: ${label}`
  }
  if (f.kind === "platform")
    return [
      p.platform?.name ?? p.platform_name,
      p.eol ? `(${p.eol.product} ${p.eol.cycle})` : "",
    ]
      .filter(Boolean)
      .join(" ")
  if (f.kind === "application" || f.kind === "link")
    return p.application?.name ?? p.application_name ?? ""
  if (f.kind === "join")
    return `${[p.application?.name, p.version].filter(Boolean).join(" ")} to ${p.name}`
  if (f.kind === "software")
    return [p.application?.name ?? p.application_name, p.version]
      .filter(Boolean)
      .join(" ")
  return p.identifier ?? ""
}

function evidenceText(e: FindingEvidence): string {
  return e.banner || e.rule || e.service_name || ""
}

/** An inventory finding's evidence: the OS the read found, or the
 * packages; the hosts with them in the hover text. */
function inventoryEvidence(f: DiscoveryFinding): [string, string] {
  if (f.outpost) {
    const { address, hostname } = f.outpost
    const from = `Calls from ${address}`
    return [from, hostname ? `${from}, its own name is ${hostname}` : from]
  }
  if (f.kind === "platform") {
    const os = f.os
    const text = os ? os.pretty_name || `${os.os_id} ${os.version_id}` : ""
    const now = f.proposal.current
    const from = `Platform now: ${(typeof now === "object" && now?.name) || "none"}`
    return [text, text ? `${text} · ${from}` : from]
  }
  if (f.proposal.value !== undefined) {
    const from = (f.proposal.sources ?? []).map((s) => s.label).join(", ")
    const now = `Recorded: ${String(f.proposal.current ?? "") || "none"}`
    return [from, `${from} · ${now}`]
  }
  const pkgs = f.packages ?? []
  const names = [...new Set(pkgs.map((e) => e.package))].join(", ")
  const more = (f.proposal.hosts ?? 0) - 10
  const full = [
    (f.proposal.package_names ?? []).join(", "),
    ...pkgs.slice(0, 10).map((e) => `${e.name} · ${e.package} ${e.version}`),
    more > 0 ? `+${more} more` : "",
  ]
    .filter(Boolean)
    .join("; ")
  return [names, full]
}

/** The second line of an inventory proposal: what accepting creates. */
function inventoryNote(f: DiscoveryFinding): string {
  if (f.kind === "platform") return f.proposal.platform ? "" : " · new platform"
  if (f.kind === "application") return " · new application"
  return ""
}

/** Accepted findings: what, where, and who or which profile accepted it. */
export function buildAcceptedColumns(): ColumnDef<AcceptedFinding, unknown>[] {
  return [
    selectionColumn<AcceptedFinding>(),
    {
      id: "host",
      accessorFn: (r) => r.host?.name ?? "",
      header: ({ column }) => <SortHeader column={column} label="Host" />,
      cell: ({ row }) =>
        row.original.host ? <HostLink host={row.original.host} /> : dash,
      meta: { label: "Host" },
    },
    {
      id: "title",
      accessorKey: "title",
      header: ({ column }) => <SortHeader column={column} label="Accepted" />,
      cell: ({ row }) => (
        <TruncatedText className="text-sm">{row.original.title}</TruncatedText>
      ),
      meta: {
        label: "Accepted",
        facet: {
          kind: "enum",
          label: "Proposal",
          get: (r: AcceptedFinding) => r.kind,
          formatValue: (v) => ({ label: labelOf(FINDING_KIND_LABELS, v) }),
        },
      },
    },
    {
      id: "confidence",
      accessorKey: "confidence",
      header: ({ column }) => <SortHeader column={column} label="Confidence" />,
      cell: ({ row }) =>
        row.original.confidence ? (
          <ConfidenceBadge value={row.original.confidence} />
        ) : (
          dash
        ),
      meta: { label: "Confidence", facet: confidenceFacet<AcceptedFinding>() },
    },
    {
      id: "by",
      accessorFn: (r) => (r.automatic ? r.profile : r.accepted_by),
      header: ({ column }) => (
        <SortHeader column={column} label="Accepted by" />
      ),
      cell: ({ row }) =>
        row.original.automatic ? (
          <span className="flex flex-col text-xs leading-tight whitespace-nowrap">
            {row.original.profile}
            <span className="text-muted-foreground">Automatically</span>
          </span>
        ) : (
          <span className="text-xs whitespace-nowrap">
            {row.original.accepted_by || dash}
          </span>
        ),
      meta: {
        label: "Accepted by",
        facet: {
          kind: "enum",
          label: "Accepted by",
          get: (r: AcceptedFinding) =>
            r.automatic ? `Profile ${r.profile}` : r.accepted_by || "Unknown",
          formatValue: (v) => ({ label: v }),
        },
      },
    },
    {
      id: "accepted_at",
      accessorKey: "accepted_at",
      header: ({ column }) => <SortHeader column={column} label="When" />,
      cell: ({ row }) => <TimeCell iso={row.original.accepted_at} />,
      meta: { label: "When" },
    },
  ]
}

/** What to know before accepting. */
function findingNote(f: DiscoveryFinding): string {
  return loginNote(f)
}

/** The shared logins that start to cover the host with a platform. */
export function loginNote(f: DiscoveryFinding): string {
  if (!f.logins?.length) return ""
  const names = f.logins.filter(Boolean)
  return names.length
    ? `Danbyte will then sign in to this host with ${names.join(", ")}`
    : "A shared login will then be used for this host"
}

/** The review queue, read left to right: where, which port, what is
 * proposed, how sure, from what, the evidence (the elastic column), when.
 * Actions stay pinned at the right edge. */
export function buildFindingColumns(
  opts: {
    actions?: (f: DiscoveryFinding) => React.ReactNode
    /** Why a finding was not accepted, by its id. */
    reasons?: ReadonlyMap<string, string>
    /** Drop columns: a host's own page leaves `host` out. */
    omit?: string[]
    /** The page asks about shared logins when accepting (`LoginQuestion`):
     * the rows leave them out. */
    asksLogins?: boolean
  } = {}
): ColumnDef<DiscoveryFinding, unknown>[] {
  const cols: ColumnDef<DiscoveryFinding, unknown>[] = [
    selectionColumn<DiscoveryFinding>(),
    {
      id: "host",
      accessorFn: (f) => f.host?.name ?? f.evidence.at(0)?.address ?? "",
      header: ({ column }) => <SortHeader column={column} label="Host" />,
      cell: ({ row }) => {
        const f = row.original
        const first = f.evidence.at(0)
        return (
          <span className="flex max-w-[8rem] flex-col text-xs leading-tight whitespace-nowrap">
            {f.host?.kind === "ip_address" ? (
              <Link
                to="/ips/$id"
                params={{ id: f.host.id }}
                className="link font-mono"
              >
                {f.host.name}
              </Link>
            ) : f.host ? (
              <TruncatedText title={f.host.name}>
                <Host
                  device={f.host.kind === "device" ? f.host : null}
                  vm={f.host.kind === "virtual_machine" ? f.host : null}
                />
              </TruncatedText>
            ) : f.proposal.hosts !== undefined ? (
              <span className="num">
                {f.proposal.hosts ?? 0}{" "}
                {f.proposal.hosts === 1 ? "host" : "hosts"}
              </span>
            ) : f.evidence.length > 1 ? (
              <span className="num">{f.evidence.length} hosts</span>
            ) : null}
            {f.host?.kind === "ip_address" ? (
              <span className="text-muted-foreground">No device or VM</span>
            ) : (
              first &&
              (f.host || f.evidence.length === 1) && (
                <span className="font-mono text-muted-foreground">
                  {first.address}
                </span>
              )
            )}
          </span>
        )
      },
      meta: {
        label: "Host",
        facet: {
          kind: "enum",
          label: "Found on",
          get: (f: DiscoveryFinding) => f.host?.kind ?? "several",
          formatValue: (v) => ({ label: labelOf(HOST_KIND_LABELS, v) }),
        },
      },
    },
    {
      id: "port",
      accessorFn: (f) => f.proposal.port ?? f.evidence.at(0)?.port ?? 0,
      header: ({ column }) => <SortHeader column={column} label="Port" />,
      cell: ({ row }) => {
        const f = row.original
        const port = f.proposal.port ?? f.evidence.at(0)?.port
        const protocol = f.proposal.protocol ?? f.evidence.at(0)?.protocol
        if (port == null) return dash
        const others = new Set(f.evidence.map((e) => e.port)).size - 1
        return (
          <span className="num font-mono text-xs whitespace-nowrap">
            {protocol}/{port}
            {others > 0 && (
              <span className="text-muted-foreground"> +{others}</span>
            )}
          </span>
        )
      },
      meta: { label: "Port" },
    },
    {
      id: "kind",
      accessorFn: (f) => `${f.kind} ${proposalText(f)}`,
      header: ({ column }) => <SortHeader column={column} label="Proposal" />,
      cell: ({ row }) => {
        const f = row.original
        const p = f.proposal
        const note = opts.asksLogins && f.logins?.length ? "" : findingNote(f)
        const what =
          f.kind === "cpe" && p.application
            ? `${proposalText(f)} for ${p.application.name}`
            : proposalText(f)
        return (
          <span className="flex max-w-[10rem] flex-col leading-tight">
            <TruncatedText
              className={f.kind === "cpe" ? "font-mono text-xs" : "text-sm"}
            >
              {what}
            </TruncatedText>
            <span className="flex min-w-0 items-center gap-1">
              <TruncatedText className="text-xs text-muted-foreground">
                {labelOf(FINDING_KIND_LABELS, f.kind) +
                  (f.kind === "software" && !p.application
                    ? " · new application"
                    : fromInventory(f)
                      ? inventoryNote(f)
                      : "")}
              </TruncatedText>
              {f.ignored && <Badge variant="secondary">Ignored</Badge>}
            </span>
            {note && (
              <span className="text-xs whitespace-normal text-amber-600 dark:text-amber-400">
                {note}
              </span>
            )}
            {opts.reasons?.has(f.id) && (
              <span className="text-xs whitespace-normal text-destructive">
                {opts.reasons.get(f.id)}
              </span>
            )}
          </span>
        )
      },
      meta: {
        label: "Proposal",
        facet: {
          kind: "enum",
          label: "Proposal",
          get: (f: DiscoveryFinding) => f.kind,
          formatValue: (v) => ({ label: labelOf(FINDING_KIND_LABELS, v) }),
        },
      },
    },
    // To take all hosts of one release at once. `?platform=<id>` links here.
    {
      id: "platform",
      accessorFn: (f) => (f.kind === "platform" ? proposalText(f) : ""),
      header: ({ column }) => <SortHeader column={column} label="Platform" />,
      cell: ({ row }) =>
        row.original.kind === "platform" ? proposalText(row.original) : dash,
      meta: {
        label: "Platform",
        defaultHidden: true,
        facet: {
          kind: "enum",
          label: "Platform",
          get: (f: DiscoveryFinding) =>
            f.kind === "platform"
              ? (f.proposal.platform?.id ?? f.proposal.platform_name ?? null)
              : null,
          formatValue: (v, f) => ({ label: proposalText(f) || v }),
        },
      },
    },
    {
      id: "confidence",
      accessorKey: "confidence",
      header: ({ column }) => <SortHeader column={column} label="Confidence" />,
      cell: ({ row }) => <ConfidenceBadge value={row.original.confidence} />,
      meta: {
        label: "Confidence",
        facet: confidenceFacet<DiscoveryFinding>(),
      },
    },
    {
      id: "source",
      accessorFn: findingSource,
      header: "Source",
      enableSorting: false,
      cell: ({ row }) => {
        const src = findingSource(row.original)
        return src ? (
          <span className="text-xs whitespace-nowrap">{sourceLabel(src)}</span>
        ) : (
          dash
        )
      },
      meta: {
        label: "Source",
        facet: {
          kind: "enum",
          label: "Source",
          get: findingSource,
          formatValue: (v) => ({ label: sourceLabel(v) }),
        },
      },
    },
    {
      id: "evidence",
      accessorFn: (f) => {
        if (f.outpost || fromInventory(f)) return inventoryEvidence(f)[0]
        const first = f.evidence.at(0)
        return first ? evidenceText(first) : ""
      },
      header: "Evidence",
      enableSorting: false,
      cell: ({ row }) => {
        const ev = row.original.evidence
        if (row.original.outpost || fromInventory(row.original)) {
          const [text, full] = inventoryEvidence(row.original)
          if (!text) return dash
          return (
            <span className="block w-0 min-w-full">
              <TruncatedText
                className="block font-mono text-xs text-muted-foreground"
                title={full}
              >
                {text}
              </TruncatedText>
            </span>
          )
        }
        if (ev.length === 0) return dash
        const full = ev
          .slice(0, 10)
          .map(
            (e) =>
              `${e.address}:${e.port}/${e.protocol} · ${labelOf(SOURCE_LABELS, e.source)}` +
              (e.rule ? ` · ${e.rule}` : "") +
              (e.banner ? ` · ${e.banner}` : "")
          )
          .concat(ev.length > 10 ? [`+${ev.length - 10} more`] : [])
          .join("; ")
        // Zero intrinsic width: the column takes what the others leave and
        // the text truncates inside it, the full evidence on hover.
        return (
          <span className="block w-0 min-w-full">
            <TruncatedText
              className="block font-mono text-xs text-muted-foreground"
              title={full}
            >
              {evidenceText(ev[0]) || `${ev[0].address}:${ev[0].port}`}
            </TruncatedText>
          </span>
        )
      },
      meta: { label: "Evidence" },
    },
    {
      id: "last_seen",
      accessorFn: findingLastSeen,
      header: ({ column }) => <SortHeader column={column} label="Last seen" />,
      cell: ({ row }) => {
        const last = findingLastSeen(row.original)
        return last ? <TimeCell iso={last} /> : dash
      },
      meta: { label: "Last seen" },
    },
  ]
  if (opts.actions) {
    const render = opts.actions
    cols.push({
      id: "actions",
      header: "",
      enableSorting: false,
      cell: ({ row }) => render(row.original),
      meta: { label: "Actions" },
    })
  }
  return cols.filter((c) => !opts.omit?.includes(c.id ?? ""))
}
