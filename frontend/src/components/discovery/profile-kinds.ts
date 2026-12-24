import type { DiscoveryProfileKind } from "@/lib/api"

// What a discovery profile does (#451), in the order it runs: ports first, so
// that a login that fails comes last.

export const PROFILE_KINDS: {
  value: DiscoveryProfileKind
  label: string
  /** One line: what it does, and whether it logs in. */
  does: string
}[] = [
  {
    value: "service_scan",
    label: "Open ports",
    does: "Connects to the ports of each address and reads what answers. Doesn't log in.",
  },
  {
    value: "inventory",
    label: "Installed software",
    does: "Logs in to each device and VM over SSH or WinRM and reads its packages.",
  },
]

export const PROFILE_KIND_LABELS: Record<string, string> = Object.fromEntries(
  PROFILE_KINDS.map((k) => [k.value, k.label])
)

/** "Open ports and installed software". */
export function kindsLabel(kinds: readonly DiscoveryProfileKind[]): string {
  return PROFILE_KINDS.filter((k) => kinds.includes(k.value))
    .map((k, i) => (i ? k.label.toLowerCase() : k.label))
    .join(" and ")
}
