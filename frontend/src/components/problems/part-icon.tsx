import {
  AppWindow,
  Box,
  Cable,
  Cpu,
  EthernetPort,
  Globe,
  HardDrive,
  MapPin,
  Monitor,
  Network,
  Package,
  Plug,
  Route,
  Server,
  Snowflake,
  Waypoints,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { cn } from "@/lib/utils"

const ICONS: [LucideIcon, string][] = [
  [Server, "device devicetype virtualchassis station iosystem"],
  [Monitor, "virtualmachine cluster"],
  [
    EthernetPort,
    "interface vminterface consoleport consoleserverport frontport rearport",
  ],
  [
    Route,
    "bgpsession bgpinstance ospfinstance isisinstance eigrpinstance staticroute vtep ldpinstance ospfarea bgppeergroup routingpolicy prefixlist ethernetsegment",
  ],
  [Cpu, "platform"],
  [AppWindow, "installedsoftware application service"],
  [HardDrive, "virtualdisk"],
  [Package, "module inventoryitem antenna moduletype"],
  [Plug, "powerport poweroutlet powerfeed powerpanel"],
  [Snowflake, "coolingintake coolingoutflow coolingfeed coolingsource"],
  [Network, "vlan vrf l2vpn wirelesslan virtualswitch"],
  [Globe, "ipaddress prefix natrule fhrpgroup"],
  [Cable, "cable cabletype traytype"],
  [Waypoints, "circuit provider providernetwork tunnel"],
  [MapPin, "site location room"],
]
const BY_KIND = new Map(
  ICONS.flatMap(([icon, kinds]) => kinds.split(" ").map((k) => [k, icon]))
)

export function PartIcon({
  kind,
  className,
}: {
  kind: string
  className?: string
}) {
  const Icon = BY_KIND.get(kind) ?? Box
  return (
    <Icon
      aria-hidden
      className={cn("h-3.5 w-3.5 shrink-0 text-muted-foreground", className)}
    />
  )
}
