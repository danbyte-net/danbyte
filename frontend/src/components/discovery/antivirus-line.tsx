import type { HostAntivirus, HostOsFact, WindowsSource } from "@/lib/api"
import { Badge } from "@/components/ui/badge"
import { InfoTip } from "@/components/ui/info-tip"
import { TimeCell } from "@/components/cells/time-ago"
import { MayReadLink } from "@/components/discovery/windows-parts"

// The antivirus of a Windows host: found, none found, or nobody could look. The
// last two never read the same.

const STATE = {
  on: { label: "On", variant: "success" },
  off: { label: "Off", variant: "warning" },
  passive: { label: "Passive", variant: "secondary" },
  "": { label: "State not known", variant: "secondary" },
} as const

const SOURCE: Record<Exclude<WindowsSource, "">, string> = {
  cim: "WMI",
  registry: "Registry",
  files: "Folders",
  services: "Driver in the registry",
  process: "Running process",
}

const WHAT = { name: "Name", state: "State", signatures: "Signatures" } as const

export function AntivirusLine({ os }: { os: HostOsFact }) {
  if (!os.antivirus) return null
  const programs = os.antivirus_programs ?? []
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
      <span>Antivirus</span>
      {programs.map((a) => (
        <Program key={a.name} program={a} />
      ))}
      {os.antivirus === "none" && programs.length === 0 && (
        <Badge variant="warning">None found</Badge>
      )}
      {os.antivirus === "unknown" && (
        <span className="flex items-center gap-1 text-amber-700 dark:text-amber-400">
          {programs.length ? "Others not known" : "Not known"}
          <Why os={os} />
        </span>
      )}
    </p>
  )
}

function Program({ program: a }: { program: HostAntivirus }) {
  const state = STATE[a.state]
  return (
    <span className="flex items-center gap-1.5">
      <span className="text-foreground">{a.name}</span>
      <Badge variant={state.variant}>{state.label}</Badge>
      {a.signatures_at && (
        <span className="flex items-center gap-1">
          Signatures <TimeCell iso={a.signatures_at} />
        </span>
      )}
      <InfoTip>
        {a.builtin && <span className="block">Part of Windows</span>}
        {(["name", "state", "signatures"] as const).map((k) => {
          const source = a.sources[k]
          return source ? (
            <span key={k} className="block">
              {WHAT[k]}: {SOURCE[source]}
            </span>
          ) : null
        })}
      </InfoTip>
    </span>
  )
}

/** Why nobody knows whether there is another one. */
function Why({ os }: { os: HostOsFact }) {
  const part = os.windows_parts.antivirus
  return (
    <InfoTip>
      {part?.state === "not_applicable"
        ? "Windows Server has no list of antivirus programs. Danbyte finds the ones whose driver it knows."
        : part?.state === "refused"
          ? "The account may not read the list of antivirus programs. Danbyte finds the ones whose driver it knows."
          : part?.state === "read"
            ? "The list was read, but not if the antivirus is on."
            : "The list of antivirus programs could not be read. The next read tries again."}{" "}
      <MayReadLink />
      {part?.error && (
        <span className="mt-1 block font-mono">{part.error}</span>
      )}
    </InfoTip>
  )
}
