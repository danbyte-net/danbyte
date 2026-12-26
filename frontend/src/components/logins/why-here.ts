import type { SharedCredential, SharedLoginReason } from "@/lib/api"

const BY: Record<Exclude<SharedLoginReason["by"], "host" | "all">, string> = {
  role: "role",
  device_type: "device type",
  platform: "platform",
  site: "site",
  tag: "tag",
}

/** Why a shared login is used here, in a line. */
export function whyHere(why: SharedLoginReason[], noun: string): string {
  const rule = why.flatMap((w) =>
    w.by === "host" || w.by === "all" ? [] : [`${BY[w.by]} ${w.name}`]
  )
  const parts = [
    why.some((w) => w.by === "host") && `Set on this ${noun}`,
    why.some((w) => w.by === "all") && "For all hosts",
    rule.length > 0 && `By ${rule.join(", ")}`,
  ].filter((p): p is string => !!p)
  return parts
    .map((p, i) => (i ? p.charAt(0).toLowerCase() + p.slice(1) : p))
    .join(", and ")
}

/** The rule of a shared login: "Role Core switch or Access, and site HQ". */
export function ruleInWords(c: SharedCredential): string {
  const only =
    c.applies_to_devices === c.applies_to_vms
      ? ""
      : c.applies_to_devices
        ? "devices only"
        : "virtual machines only"
  const lists = c.all_hosts
    ? []
    : (
        [
          ["role", c.scope.roles],
          ["device type", c.scope.device_types],
          ["platform", c.scope.platforms],
          ["site", c.scope.sites],
          ["tag", c.scope.tags],
        ] as const
      ).filter(([, rows]) => rows.length > 0)
  if (!c.all_hosts && !lists.length) return ""
  const text = c.all_hosts
    ? "All hosts"
    : lists
        .map(
          ([what, rows]) => `${what} ${rows.map((r) => r.name).join(" or ")}`
        )
        .join(", and ")
  const said = text.charAt(0).toUpperCase() + text.slice(1)
  return only ? `${said}, ${only}` : said
}
