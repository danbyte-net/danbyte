import * as React from "react"
import {
  Link,
  useLocation,
  useNavigate,
  useRouterState,
} from "@tanstack/react-router"
import {
  AlignVerticalSpaceAround,
  Activity,
  ArrowDown,
  ArrowUp,
  AppWindow,
  ArrowDownUp,
  BellRing,
  CircleCheck,
  BookOpen,
  Bookmark,
  Boxes,
  Building2,
  Cable as CableIcon,
  CalendarClock,
  CalendarDays,
  CalendarX,
  ChevronDown,
  ChevronsDownUp,
  ChevronsUpDown,
  CircleUserRound,
  Clock,
  Cloud,
  Columns3,
  Contact,
  Container,
  CircuitBoard,
  Cpu,
  DoorClosed,
  Plug,
  ExternalLink,
  EyeOff,
  Factory,
  FileSignature,
  Fingerprint,
  Filter,
  Folder,
  FolderArchive,
  Gauge,
  FolderTree,
  GitBranch,
  FileStack,
  GitCompareArrows,
  GitFork,
  GitPullRequestArrow,
  Globe,
  Group,
  Hash,
  History,
  KeyRound,
  Landmark,
  LandPlot,
  BrickWall,
  Layers,
  Layers3,
  LayoutDashboard,
  LayoutGrid,
  LayoutPanelTop,
  ArrowLeftRight,
  LayoutTemplate,
  DraftingCompass,
  ListChecks,
  Locate,
  LogOut,
  Map as MapIcon,
  MonitorSmartphone,
  MoreHorizontal,
  Network,
  Package,
  Plus,
  Printer,
  Puzzle,
  PhoneCall,
  Radio,
  RefreshCw,
  Rocket,
  Route as RouteIcon,
  Signpost,
  Rows3,
  Rows4,
  Server,
  Settings as SettingsIcon,
  Share2,
  Shield,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Target,
  Snowflake,
  Split,
  SquareKanban,
  SquareStack,
  SwatchBook,
  Tag,
  Tags as TagsIcon,
  Trash2,
  Upload,
  UserCog,
  UserMinus,
  Users,
  UsersRound,
  Waves,
  Waypoints,
  Bot,
  FileCode,
  ScanSearch,
  Webhook,
  Workflow,
  Truck,
  Wrench,
  Zap,
  ListFilter,
  Shapes,
  Cable,
  Library,
  Megaphone,
  MonitorDown,
  Spline,
} from "lucide-react"

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarRail,
  useSidebar,
} from "@/components/ui/sidebar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { TruncatedText } from "@/components/ui/truncated-text"
import { TenantTile } from "@/components/tenant-tile"
import { UserAvatar } from "@/components/user-avatar"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import {
  api,
  auth,
  type Bookmark as BookmarkRow,
  type BookmarkFolder,
  type SystemInfo,
  type TenantPicker,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { cn } from "@/lib/utils"
import { docsUrl } from "@/lib/docs"
import { signedOut } from "@/lib/kept-here"
import { openWhatsNew } from "@/lib/whats-new"
import { openGettingStarted } from "@/lib/setup-events"
import { closeAllTerminals } from "@/lib/terminal-sessions"
import { useMe } from "@/lib/use-me"
import { settingsDoor, toSetting } from "@/lib/settings-catalog"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { useVulnSettings } from "@/components/vulnerabilities/use-vuln-settings"
import { useBookmarks } from "@/lib/use-bookmarks"
import { usePluginUi } from "@/lib/plugins"
import { useMenuLook } from "@/lib/menu-look"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { LazyDynamicIcon } from "@/components/dynamic-icon-lazy"
import { apiErrorToast } from "@/lib/api-toast"
import { useSwitchTenant } from "@/lib/use-switch-tenant"
import { SiteSwitcher } from "@/components/site-switcher"
import { naturalCompare } from "@/lib/natural-sort"
import {
  parseLayout,
  listSidebar,
  setHidden,
  type SidebarLayout,
} from "@/lib/sidebar-layout"

// Information architecture mirrors the original Danbyte CLAUDE.md - the
// order is load-bearing (matches the user's mental model). Stub `/foo`
// routes 404 until their .tsx file lands in src/routes/.

// How a nav item earns its place in the sidebar. The visibility gate mirrors
// the API so the nav never advertises a page that would only 403:
//   • `objectType`  - single RBAC object-type slug (Django `model_name`); shown
//                     when the user can `view` it in the active tenant.
//   • `anyOf`       - aggregate pages that read several types (MACs, Topology,
//                     Monitoring, Alerts); shown when ANY is viewable.
//   • `perm`        - a flat permission slug (`useMe().can`), for pages with no
//                     single owning object type (Change log, External sync).
//   • none of these - genuinely universal (Dashboard landing, own Preferences);
//                     always shown to a signed-in user.
type NavItem = {
  title: string
  url: string
  icon: React.ComponentType<{ className?: string }>
  objectType?: string
  anyOf?: string[]
  perm?: string
  /** Also require one of these Settings → Integrations toggles to be on. */
  integration?: Array<
    | "dhcp"
    | "dns"
    | "virtualization"
    | "ai"
    | "zabbix"
    | "prtg"
    | "oxidized"
    | "servicenow"
    | "catalyst"
    | "discovery"
  >
  /** Also require this deployment-wide feature to be on. */
  feature?: "vulnerabilities"
}
// A cluster is a labelled run of items inside a section (rendered as a small
// sub-heading). `label` is optional - a single unlabelled cluster renders as a
// plain list, so short sections stay flat.
type NavCluster = {
  label?: string
  items: NavItem[]
}
type NavSection = {
  /** Stable id a personal sidebar layout refers to (#285) - never rename. */
  id: string
  label: string
  icon: React.ComponentType<{ className?: string }>
  /** Belongs at the bottom, in a menu that has one (#589): the standard menu
   * is one list. */
  bottom?: boolean
  clusters: NavCluster[]
}

/** One menu entry as the sidebar renders it, after the RBAC gate: core,
 * plugin and Admin entries alike. `id` is the URL - what a personal layout
 * stores to hide or order it. */
export type SidebarEntry = {
  id: string
  title: string
  url: string
  icon?: React.ComponentType<{ className?: string }>
  /** Plugin entries name a Lucide icon instead. */
  iconName?: string
  /** Ships as its own row at the bottom (a plugin's `bottom=True`). */
  bottom?: boolean
}
export type SidebarSection = {
  id: string
  label: string
  icon: React.ComponentType<{ className?: string }>
  bottom?: boolean
  clusters: { label?: string; items: SidebarEntry[] }[]
}

const ADMIN_ITEMS: SidebarEntry[] = [
  { id: "/users", title: "Users", url: "/users", icon: UsersRound },
  { id: "/groups", title: "Groups", url: "/groups", icon: UserCog },
  {
    id: "/permissions",
    title: "Permissions",
    url: "/permissions",
    icon: ShieldCheck,
  },
]

/**
 * The menu this user may see, as shipped: core sections, then plugin
 * sections, then Admin - each entry already through the same gate as the API,
 * so the nav never advertises a page that would only 403. The personal layout
 * (lib/sidebar-layout) is applied on top of this, by the sidebar and by the
 * Preferences editor alike.
 */
export function useSidebarModel(): SidebarSection[] {
  const { canManage, canDo, can } = useMe()
  const pluginUi = usePluginUi()
  // Integration-gated items also need their tenant toggle on (Settings →
  // Integrations). Cached: this changes rarely and the page 404s anyway.
  const integrations = useQuery({
    queryKey: ["integrations-enabled"],
    queryFn: () => api<Record<string, boolean>>("/api/integrations/enabled/"),
    staleTime: 5 * 60_000,
  })
  // Vulnerability data is deployment-wide and off by default (#451).
  const vulns = useVulnSettings()
  const itemVisible = (item: NavItem): boolean => {
    if (item.feature === "vulnerabilities" && !vulns.enabled) return false
    if (
      item.integration &&
      !item.integration.some((k) => integrations.data?.[k])
    )
      return false
    if (item.perm && !can(item.perm)) return false
    if (item.objectType) return canDo(item.objectType, "view")
    if (item.anyOf) return item.anyOf.some((t) => canDo(t, "view"))
    return true
  }
  // Drop RBAC-hidden items, then any cluster (and section) left empty so a
  // sub-heading never dangles over zero links.
  const core: SidebarSection[] = sections
    .map((section) => ({
      id: section.id,
      label: section.label,
      icon: section.icon,
      bottom: section.bottom,
      clusters: section.clusters
        .map((cluster) => ({
          label: cluster.label,
          items: cluster.items.filter(itemVisible).map((i) => ({
            id: i.url,
            title: i.title,
            url: i.url,
            icon: i.icon,
          })),
        }))
        .filter((cluster) => cluster.items.length > 0),
    }))
    .filter((section) => section.clusters.length > 0)

  // Server-driven plugin nav: group enabled plugins' items by their `section`,
  // gated by the SAME RBAC rule as core nav (object_type/perm).
  const pluginNav = (pluginUi.data?.nav ?? []).filter((n) =>
    n.object_type ? canDo(n.object_type, "view") : n.perm ? can(n.perm) : true
  )
  const pluginGroups = new Map<string, SidebarEntry[]>()
  for (const item of pluginNav) {
    const key = item.section || "Plugins"
    if (!pluginGroups.has(key)) pluginGroups.set(key, [])
    pluginGroups.get(key)!.push({
      id: item.url,
      title: item.title,
      url: item.url,
      iconName: item.icon,
      bottom: item.bottom,
    })
  }
  const atBottom = new Set(
    (pluginUi.data?.sections ?? []).filter((s) => s.bottom).map((s) => s.title)
  )
  const plugins: SidebarSection[] = Array.from(pluginGroups.entries()).map(
    ([label, items]) => ({
      id: `plugin:${label}`,
      label,
      icon: Puzzle,
      bottom: atBottom.has(label),
      clusters: [{ items }],
    })
  )

  // Admin RBAC management (for users.manage). Settings + Docs live in the
  // user popover, not here.
  const admin: SidebarSection[] = canManage
    ? [
        {
          id: "admin",
          label: "Admin",
          icon: UserCog,
          bottom: true,
          clusters: [{ items: ADMIN_ITEMS }],
        },
      ]
    : []
  return [...core, ...plugins, ...admin]
}

/** The signed-in user's saved sidebar layout (own → tenant default), and a
 * setter that saves one. Null = the menu as shipped. */
export function useSidebarLayout() {
  const { values, setPref, saving } = useUserPrefs()
  const layout = React.useMemo(
    () => parseLayout(values.sidebar),
    [values.sidebar]
  )
  return {
    layout,
    saving,
    save: (next: SidebarLayout | null) => setPref("sidebar", next),
  }
}

export function EntryIcon({
  entry,
  className,
}: {
  entry: SidebarEntry
  className?: string
}) {
  if (entry.icon) return <entry.icon className={className} />
  if (entry.iconName)
    return <LazyDynamicIcon name={entry.iconName} className={className} />
  return null
}

/** Pages without a menu entry of their own light up the one they belong to. */
const NAV_HOME: Record<string, string> = {
  "/blueprint-deployments": "/blueprints",
  "/io-systems": "/stations",
  "/tag-rules": "/rules",
  "/compliance-rules": "/rules",
}

export function navPath(pathname: string): string {
  const base = `/${pathname.split("/")[1]}`
  const home = NAV_HOME[base]
  return home ? home + pathname.slice(base.length) : pathname
}

/** The one nav URL that owns `pathname`: the longest entry that is the path
 *  or a parent of it, so nested entries (/planning/calendar) win over their
 *  parent (/planning) instead of both lighting up (#418). */
export function activeNavUrl(
  pathname: string,
  urls: readonly string[]
): string | null {
  let best: string | null = null
  for (const u of urls) {
    if (pathname !== u && !pathname.startsWith(u + "/")) continue
    if (best === null || u.length > best.length) best = u
  }
  return best
}

/** The favorite somebody is on: the one saved with just this address, else the one of
 *  the page, whatever its filters are now. */
export function activeFavorite(
  pathname: string,
  search: string,
  urls: readonly string[]
): string | null {
  const here = pathname + search
  if (urls.includes(here)) return here
  return activeNavUrl(
    navPath(pathname),
    urls.filter((u) => !/[?#]/.test(u))
  )
}

export const sections: NavSection[] = [
  {
    id: "organization",
    label: "Organization",
    icon: Users,
    clusters: [
      {
        items: [
          {
            title: "Tenants",
            url: "/tenants",
            icon: Users,
            objectType: "tenant",
          },
        ],
      },
      {
        label: "Work",
        items: [
          {
            title: "Planning",
            url: "/planning",
            icon: SquareKanban,
            objectType: "plannedchange",
          },
          {
            title: "Change sets",
            url: "/change-sets",
            icon: FileStack,
            objectType: "changeset",
          },
          {
            title: "Calendar",
            url: "/planning/calendar",
            icon: CalendarDays,
            // Also the changes at the sites one looks after.
            anyOf: ["task", "changeset", "plannedchange"],
          },
          {
            title: "On-call",
            url: "/on-call",
            icon: PhoneCall,
            objectType: "oncallteam",
          },
          {
            // For everybody: a user finds their own reports here.
            title: "Problems",
            url: "/problems",
            icon: Megaphone,
          },
          {
            title: "Maintenance",
            url: "/maintenance",
            icon: Wrench,
            objectType: "maintenanceevent",
          },
          {
            title: "Deliveries",
            url: "/deliveries",
            icon: Truck,
            objectType: "delivery",
          },
          {
            title: "Blueprints",
            url: "/blueprints",
            icon: DraftingCompass,
            objectType: "blueprint",
          },
        ],
      },
      {
        label: "Sites",
        items: [
          {
            title: "Regions",
            url: "/regions",
            icon: Globe,
            objectType: "region",
          },
          {
            title: "Sites",
            url: "/sites",
            icon: Building2,
            objectType: "site",
          },
          {
            title: "Locations",
            url: "/locations",
            icon: FolderTree,
            objectType: "location",
          },
          {
            title: "Location types",
            url: "/location-types",
            icon: Shapes,
            objectType: "locationtype",
          },
          {
            title: "Area types",
            url: "/area-types",
            icon: LandPlot,
            objectType: "areatype",
          },
          {
            title: "Building materials",
            url: "/building-materials",
            icon: BrickWall,
            objectType: "buildingmaterial",
          },
          {
            title: "Rooms",
            url: "/rooms",
            icon: DoorClosed,
            objectType: "room",
          },
        ],
      },
      {
        label: "Contacts",
        items: [
          {
            title: "Contacts",
            url: "/contacts",
            icon: Contact,
            objectType: "contact",
          },
          {
            title: "Contact groups",
            url: "/contact-groups",
            icon: UsersRound,
            objectType: "contactgroup",
          },
          {
            title: "Contact roles",
            url: "/contact-roles",
            icon: UserCog,
            objectType: "contactrole",
          },
        ],
      },
    ],
  },
  {
    id: "ipam",
    label: "IPAM",
    icon: Network,
    clusters: [
      {
        label: "IP management",
        items: [
          {
            title: "Aggregates",
            url: "/aggregates",
            icon: Layers,
            objectType: "aggregate",
          },
          {
            title: "Prefixes",
            url: "/prefixes",
            icon: Network,
            objectType: "prefix",
          },
          {
            title: "IP addresses",
            url: "/ips",
            icon: Locate,
            objectType: "ipaddress",
          },
          {
            title: "IP ranges",
            url: "/ip-ranges",
            icon: Rows3,
            objectType: "iprange",
          },
          {
            title: "IP roles",
            url: "/ip-roles",
            icon: UserMinus,
            objectType: "iprole",
          },
          {
            title: "Prefix roles",
            url: "/prefix-roles",
            icon: TagsIcon,
            objectType: "prefixrole",
          },
          {
            title: "MAC addresses",
            url: "/macs",
            icon: Fingerprint,
            anyOf: ["interface", "ipaddress"],
          },
        ],
      },
      // DHCP + DNS are address-space state, so they live inside IPAM.
      // Connection config stays under Integrations; these clusters are where
      // operators read and act on what came in. Hidden until the toggle is on.
      {
        label: "DHCP",
        items: [
          {
            title: "Scopes",
            url: "/dhcp-scopes",
            icon: Network,
            objectType: "dhcpscope",
          },
          {
            title: "Reservations",
            url: "/dhcp-reservations",
            icon: Locate,
            objectType: "dhcpreservation",
          },
          {
            title: "Leases",
            url: "/dhcp-leases",
            icon: Clock,
            objectType: "dhcplease",
            integration: ["dhcp"],
          },
        ],
      },
      {
        label: "DNS",
        items: [
          {
            title: "Zones",
            url: "/dns-zones",
            icon: Layers,
            objectType: "dnszone",
          },
          {
            title: "Records",
            url: "/dns-records",
            icon: FileSignature,
            objectType: "dnsrecord",
          },
        ],
      },
      {
        label: "Numbering",
        items: [
          { title: "RIRs", url: "/rirs", icon: Globe, objectType: "rir" },
          { title: "ASNs", url: "/asns", icon: Hash, objectType: "asn" },
        ],
      },
      {
        label: "VLANs",
        items: [
          { title: "VLANs", url: "/vlans", icon: Bookmark, objectType: "vlan" },
          {
            title: "VLAN groups",
            url: "/vlan-groups",
            icon: Layers,
            objectType: "vlangroup",
          },
        ],
      },
      {
        label: "VRFs & zones",
        items: [
          { title: "VRFs", url: "/vrfs", icon: GitBranch, objectType: "vrf" },
          {
            title: "Route targets",
            url: "/route-targets",
            icon: GitPullRequestArrow,
            objectType: "routetarget",
          },
          {
            title: "Zones",
            url: "/zones",
            icon: ShieldCheck,
            objectType: "zone",
          },
        ],
      },
      {
        label: "Services",
        items: [
          {
            title: "Services",
            url: "/services",
            icon: Waypoints,
            objectType: "service",
          },
          {
            title: "Service templates",
            url: "/service-templates",
            icon: LayoutTemplate,
            objectType: "servicetemplate",
          },
          {
            title: "NAT rules",
            url: "/nat-rules",
            icon: ArrowLeftRight,
            objectType: "natrule",
          },
          {
            title: "FHRP groups",
            url: "/fhrp-groups",
            icon: Shield,
            objectType: "fhrpgroup",
          },
        ],
      },
    ],
  },
  {
    id: "dcim",
    label: "DCIM",
    icon: Server,
    clusters: [
      {
        label: "Devices",
        items: [
          {
            title: "Devices",
            url: "/devices",
            icon: Server,
            objectType: "device",
          },
          {
            title: "Device types",
            url: "/device-types",
            icon: ArrowDownUp,
            objectType: "devicetype",
          },
          {
            title: "Device roles",
            url: "/device-roles",
            icon: Tag,
            objectType: "devicerole",
          },
          {
            title: "Device profiles",
            url: "/device-profiles",
            icon: Layers3,
            objectType: "deviceprofile",
          },
          {
            title: "Device access",
            url: "/device-access",
            icon: KeyRound,
            anyOf: ["sharedcredential", "connectprotocol"],
          },
          {
            title: "Virtual chassis",
            url: "/virtual-chassis",
            icon: Layers,
            objectType: "virtualchassis",
          },
          {
            title: "Stations",
            url: "/stations",
            icon: CircuitBoard,
            objectType: "station",
          },
          {
            title: "Dependencies",
            url: "/device-dependencies",
            icon: GitFork,
            objectType: "devicedependency",
          },
          {
            title: "Dependency media",
            url: "/dependency-media",
            icon: Waypoints,
            objectType: "dependencymedium",
          },
        ],
      },
      {
        label: "Racks & cabinets",
        items: [
          {
            title: "Racks",
            url: "/racks",
            icon: Container,
            objectType: "rack",
          },
          {
            title: "Rack types",
            url: "/rack-types",
            icon: SquareStack,
            objectType: "racktype",
          },
          {
            title: "Rack roles",
            url: "/rack-roles",
            icon: Rows3,
            objectType: "rackrole",
          },
          {
            title: "Cabinets",
            url: "/cabinets",
            icon: Rows4,
            objectType: "cabinet",
          },
          {
            title: "Cabinet types",
            url: "/cabinet-types",
            icon: LayoutPanelTop,
            objectType: "cabinettype",
          },
          {
            title: "Cabinet roles",
            url: "/cabinet-roles",
            icon: SwatchBook,
            objectType: "cabinetrole",
          },
        ],
      },
      {
        label: "Cables",
        items: [
          {
            title: "Cables",
            url: "/cables",
            icon: CableIcon,
            objectType: "cable",
          },
          {
            title: "Cable types",
            url: "/cable-types",
            icon: ArrowDownUp,
            objectType: "cabletype",
          },
          {
            title: "Fibre cables",
            url: "/fiber-cables",
            icon: Spline,
            objectType: "cable",
          },
          {
            title: "Cable trays",
            url: "/cable-trays",
            icon: Columns3,
            objectType: "floorplantray",
          },
          {
            title: "Tray types",
            url: "/tray-types",
            icon: ArrowDownUp,
            objectType: "traytype",
          },
          {
            title: "Cable managers",
            url: "/cable-managers",
            icon: AlignVerticalSpaceAround,
            objectType: "rackpathway",
          },
        ],
      },
      {
        label: "Ports",
        items: [
          {
            title: "Interfaces",
            url: "/interfaces",
            icon: Workflow,
            objectType: "interface",
          },
          {
            title: "Port reservations",
            url: "/port-reservations",
            icon: Bookmark,
            objectType: "portreservation",
          },
          {
            title: "Port utilization",
            url: "/port-utilization",
            icon: Gauge,
            objectType: "device",
          },
        ],
      },
      {
        label: "Modules & parts",
        items: [
          {
            title: "Module types",
            url: "/module-types",
            icon: ArrowDownUp,
            objectType: "moduletype",
          },
          {
            title: "Pluggables",
            url: "/pluggables",
            icon: Plug,
            objectType: "accessorytype",
          },
          {
            title: "Transceivers",
            url: "/transceivers",
            icon: CableIcon,
            objectType: "inventoryitem",
          },
          {
            title: "Inventory",
            url: "/inventory",
            icon: Boxes,
            anyOf: ["inventoryitem", "module"],
          },
        ],
      },
      {
        label: "Platforms",
        items: [
          {
            title: "Platforms",
            url: "/platforms",
            icon: Cpu,
            objectType: "platform",
          },
          {
            title: "Platform groups",
            url: "/platform-groups",
            icon: Layers,
            objectType: "platformgroup",
          },
        ],
      },
      {
        label: "Manufacturers",
        items: [
          {
            title: "Manufacturers",
            url: "/manufacturers",
            icon: Factory,
            objectType: "manufacturer",
          },
          {
            title: "Device library",
            url: "/device-library",
            icon: Library,
            objectType: "devicetype",
          },
        ],
      },
    ],
  },
  {
    // Software, support and end-of-life cover virtual machines as well as
    // devices, so they sit beside DCIM rather than inside it.
    id: "software",
    label: "Software & lifecycle",
    icon: Package,
    clusters: [
      {
        label: "Applications",
        items: [
          {
            title: "Applications",
            url: "/applications",
            icon: AppWindow,
            objectType: "application",
          },
          {
            title: "Application groups",
            url: "/application-groups",
            icon: LayoutGrid,
            objectType: "applicationgroup",
          },
        ],
      },
      {
        label: "Lifecycle",
        items: [
          {
            title: "Lifecycle",
            url: "/lifecycle",
            icon: CalendarClock,
            anyOf: ["device", "virtualmachine"],
          },
          {
            title: "Vulnerabilities",
            url: "/vulnerabilities",
            icon: ShieldAlert,
            anyOf: ["device", "virtualmachine"],
            feature: "vulnerabilities",
          },
          {
            title: "Windows updates",
            url: "/windows-updates",
            icon: MonitorDown,
            objectType: "installedsoftware",
            integration: ["discovery"],
          },
          {
            title: "End-of-life products",
            url: "/eol-products",
            icon: CalendarX,
            objectType: "eolproduct",
          },
          {
            title: "Support contracts",
            url: "/support-contracts",
            icon: ShieldCheck,
            objectType: "supportcontract",
          },
        ],
      },
    ],
  },
  {
    id: "maps",
    label: "Maps",
    icon: MapIcon,
    clusters: [
      {
        items: [
          {
            title: "Site map",
            url: "/site-map",
            icon: MapIcon,
            objectType: "site",
          },
          {
            title: "Floor plans",
            url: "/floorplans",
            icon: LayoutGrid,
            objectType: "floorplan",
          },
          {
            title: "Topology",
            url: "/topology",
            icon: Share2,
            anyOf: ["device", "cable", "interface"],
          },
          {
            title: "Virtual topology",
            url: "/virtual-topology",
            icon: Waypoints,
            objectType: "virtualswitch",
          },
          {
            title: "Application map",
            url: "/application-map",
            icon: GitFork,
            objectType: "application",
          },
        ],
      },
    ],
  },
  {
    id: "circuits",
    label: "Circuits",
    icon: GitPullRequestArrow,
    clusters: [
      {
        items: [
          {
            title: "Circuits",
            url: "/circuits",
            icon: GitPullRequestArrow,
            objectType: "circuit",
          },
          {
            title: "Providers",
            url: "/providers",
            icon: Factory,
            objectType: "provider",
          },
          {
            title: "Provider networks",
            url: "/provider-networks",
            icon: Cloud,
            objectType: "providernetwork",
          },
          {
            title: "Circuit types",
            url: "/circuit-types",
            icon: Tag,
            objectType: "circuittype",
          },
        ],
      },
    ],
  },
  {
    id: "power",
    label: "Facilities",
    icon: Zap,
    clusters: [
      {
        label: "Power",
        items: [
          {
            title: "Power feeds",
            url: "/power-feeds",
            icon: Activity,
            objectType: "powerfeed",
          },
          {
            title: "Power panels",
            url: "/power-panels",
            icon: SquareStack,
            objectType: "powerpanel",
          },
        ],
      },
      {
        label: "Cooling",
        items: [
          {
            title: "Cooling sources",
            url: "/cooling-sources",
            icon: Snowflake,
            objectType: "coolingsource",
          },
          {
            title: "Cooling feeds",
            url: "/cooling-feeds",
            icon: Waves,
            objectType: "coolingfeed",
          },
        ],
      },
    ],
  },
  {
    id: "routing",
    label: "Routing",
    icon: RouteIcon,
    clusters: [
      {
        label: "BGP",
        items: [
          {
            title: "Instances",
            url: "/bgp-instances",
            icon: Server,
            objectType: "bgpinstance",
          },
          {
            title: "Sessions",
            url: "/bgp-sessions",
            icon: ArrowLeftRight,
            objectType: "bgpsession",
          },
          {
            title: "Peer groups",
            url: "/bgp-peer-groups",
            icon: UsersRound,
            objectType: "bgppeergroup",
          },
        ],
      },
      {
        label: "OSPF",
        items: [
          {
            title: "Instances",
            url: "/ospf-instances",
            icon: Workflow,
            objectType: "ospfinstance",
          },
          {
            title: "Areas",
            url: "/ospf-areas",
            icon: Network,
            objectType: "ospfarea",
          },
        ],
      },
      {
        label: "IS-IS",
        items: [
          {
            title: "Instances",
            url: "/isis-instances",
            icon: SquareStack,
            objectType: "isisinstance",
          },
        ],
      },
      {
        label: "EIGRP",
        items: [
          {
            title: "Instances",
            url: "/eigrp-instances",
            icon: Locate,
            objectType: "eigrpinstance",
          },
        ],
      },
      {
        label: "EVPN / VXLAN",
        items: [
          {
            title: "VTEPs",
            url: "/vteps",
            icon: Waypoints,
            objectType: "vtep",
          },
          {
            title: "Ethernet segments",
            url: "/ethernet-segments",
            icon: Split,
            objectType: "ethernetsegment",
          },
        ],
      },
      {
        label: "Static",
        items: [
          {
            title: "Static routes",
            url: "/static-routes",
            icon: RouteIcon,
            objectType: "staticroute",
          },
          {
            title: "Policy rules",
            url: "/policy-rules",
            icon: Signpost,
            objectType: "policyrule",
          },
        ],
      },
      {
        label: "Policy",
        items: [
          {
            title: "Routing policies",
            url: "/routing-policies",
            icon: Filter,
            objectType: "routingpolicy",
          },
          {
            title: "Prefix lists",
            url: "/prefix-lists",
            icon: ListChecks,
            objectType: "prefixlist",
          },
          {
            title: "Communities",
            url: "/communities",
            icon: Tag,
            objectType: "community",
          },
          {
            title: "Community lists",
            url: "/community-lists",
            icon: ListFilter,
            objectType: "communitylist",
          },
          {
            title: "AS-path lists",
            url: "/as-path-lists",
            icon: GitBranch,
            objectType: "aspathlist",
          },
        ],
      },
      {
        label: "RPKI",
        items: [
          {
            title: "RPKI caches",
            url: "/rpki-caches",
            icon: Server,
            objectType: "rpkicache",
          },
          {
            title: "ROAs",
            url: "/roas",
            icon: ShieldCheck,
            objectType: "roa",
          },
        ],
      },
      {
        label: "Profiles",
        items: [
          {
            title: "Keychains",
            url: "/routing-keychains",
            icon: KeyRound,
            objectType: "routingkeychain",
          },
          {
            title: "BFD profiles",
            url: "/bfd-profiles",
            icon: Zap,
            objectType: "bfdprofile",
          },
        ],
      },
    ],
  },
  {
    id: "wireless",
    label: "Wireless",
    icon: Waypoints,
    clusters: [
      {
        items: [
          {
            title: "Wireless LANs",
            url: "/wireless-lans",
            icon: Waypoints,
            objectType: "wirelesslan",
          },
          {
            title: "Wireless LAN groups",
            url: "/wireless-lan-groups",
            icon: FolderTree,
            objectType: "wirelesslangroup",
          },
        ],
      },
    ],
  },
  {
    id: "vpn",
    label: "VPN",
    icon: Shield,
    clusters: [
      {
        items: [
          {
            title: "Tunnels",
            url: "/tunnels",
            icon: Workflow,
            objectType: "tunnel",
          },
          {
            title: "Tunnel groups",
            url: "/tunnel-groups",
            icon: FolderTree,
            objectType: "tunnelgroup",
          },
          {
            title: "IPSec profiles",
            url: "/ipsec-profiles",
            icon: Shield,
            objectType: "ipsecprofile",
          },
          {
            title: "L2VPNs",
            url: "/l2vpns",
            icon: Waypoints,
            objectType: "l2vpn",
          },
        ],
      },
    ],
  },
  {
    id: "virtualization",
    label: "Virtualization",
    icon: Boxes,
    clusters: [
      {
        label: "VMs & switches",
        items: [
          {
            title: "Virtual machines",
            url: "/virtual-machines",
            icon: MonitorSmartphone,
            objectType: "virtualmachine",
          },
          {
            title: "VM groups",
            url: "/vm-groups",
            icon: Group,
            objectType: "virtualmachinegroup",
          },
          {
            title: "Virtual switches",
            url: "/virtual-switches",
            icon: Network,
            objectType: "virtualswitch",
          },
        ],
      },
      {
        label: "Clusters",
        items: [
          {
            title: "Clusters",
            url: "/clusters",
            icon: Boxes,
            objectType: "cluster",
          },
          {
            title: "Cluster types",
            url: "/cluster-types",
            icon: Layers,
            objectType: "clustertype",
          },
          {
            title: "Cluster groups",
            url: "/cluster-groups",
            icon: FolderTree,
            objectType: "clustergroup",
          },
        ],
      },
    ],
  },
  {
    // One entry per Monitoring page (it was one entry with eleven tabs): the
    // pages operators work in first, then the ones that set it up. Each page
    // keeps the gate its tab had - the Monitoring gate, Settings and Engines
    // users.manage, Discovery its own.
    id: "monitoring",
    label: "Monitoring",
    icon: Activity,
    clusters: [
      {
        label: "Operations",
        items: [
          {
            title: "Status",
            url: "/monitoring",
            icon: Activity,
            anyOf: ["checktemplate", "checkassignment", "silence"],
          },
          {
            title: "Checks",
            url: "/monitoring/checks",
            icon: CircleCheck,
            anyOf: ["checktemplate", "checkassignment", "silence"],
          },
          {
            title: "Alerts",
            url: "/alerts",
            icon: BellRing,
            anyOf: ["alertrule", "notificationchannel", "silence"],
          },
          {
            title: "SLAs",
            url: "/monitoring/sla",
            icon: Target,
            anyOf: ["checktemplate", "checkassignment", "silence"],
          },
          {
            title: "Performance",
            url: "/monitoring/performance",
            icon: Gauge,
            anyOf: ["checktemplate", "checkassignment", "silence"],
          },
          {
            title: "Discovery",
            url: "/discovery",
            icon: ScanSearch,
            objectType: "inventoryprofile",
            integration: ["discovery"],
          },
          {
            title: "Neighbours",
            url: "/neighbours",
            icon: Waypoints,
            objectType: "device",
          },
        ],
      },
      {
        label: "Setup",
        items: [
          {
            title: "Policies",
            url: "/monitoring/policies",
            icon: SlidersHorizontal,
            anyOf: ["checktemplate", "checkassignment", "silence"],
          },
          {
            title: "SNMP",
            url: "/monitoring/snmp",
            icon: Cable,
            perm: "users.manage",
            anyOf: ["snmpprofile", "snmpsensor"],
          },
          {
            title: "Settings",
            url: "/monitoring/settings",
            icon: SettingsIcon,
            perm: "users.manage",
          },
          {
            title: "Engines",
            url: "/monitoring-engines",
            icon: Radio,
            perm: "users.manage",
          },
        ],
      },
    ],
  },
  {
    id: "governance",
    label: "Governance",
    icon: ShieldCheck,
    bottom: true,
    clusters: [
      {
        label: "Certificates",
        items: [
          {
            title: "Certificates",
            url: "/certificates",
            icon: Fingerprint,
            objectType: "certificate",
          },
          {
            title: "Certificate requests",
            url: "/certificate-requests",
            icon: FileSignature,
            objectType: "certificaterequest",
          },
          {
            title: "Certificate authorities",
            url: "/certificate-issuers",
            icon: Landmark,
            objectType: "issuer",
          },
          {
            title: "Watched endpoints",
            url: "/watched-endpoints",
            icon: Globe,
            objectType: "watchedendpoint",
          },
        ],
      },
      {
        label: "Audit",
        items: [
          {
            title: "Compliance",
            url: "/compliance",
            icon: ShieldCheck,
            objectType: "compliancerule",
          },
          {
            title: "Rules",
            url: "/rules",
            icon: SlidersHorizontal,
            anyOf: ["tag", "compliancerule"],
          },
          {
            // Ungated: the API row-scopes entries to what the caller may
            // view, so every signed-in user gets a meaningful (and safe)
            // page - hiding the nav while the URL worked was just confusing.
            title: "Change log",
            url: "/audit-log",
            icon: History,
          },
          {
            title: "Jobs",
            url: "/jobs",
            icon: ListChecks,
            perm: "jobs.manage",
          },
        ],
      },
    ],
  },
  {
    id: "customize",
    label: "Customize",
    icon: SquareStack,
    bottom: true,
    clusters: [
      {
        label: "Labels & filters",
        items: [
          { title: "Tags", url: "/tags", icon: TagsIcon, objectType: "tag" },
          {
            title: "Statuses",
            url: "/statuses",
            icon: Clock,
            objectType: "status",
          },
          {
            title: "Sensitivity labels",
            url: "/sensitivity-labels",
            icon: Shield,
            objectType: "sensitivitylabel",
          },
          { title: "Saved filters", url: "/saved-filters", icon: ListFilter },
        ],
      },
      {
        label: "Fields",
        items: [
          {
            title: "Custom fields",
            url: "/custom-fields",
            icon: SquareStack,
            objectType: "customfield",
          },
          {
            title: "Custom field groups",
            url: "/custom-field-groups",
            icon: Layers,
            objectType: "customfieldgroup",
          },
        ],
      },
      {
        label: "Plans & fibre",
        items: [
          {
            title: "Floor tiles",
            url: "/floor-tile-types",
            icon: LayoutGrid,
            objectType: "floortiletype",
          },
          { title: "Fibre colors", url: "/fiber", icon: CableIcon },
        ],
      },
      {
        label: "Templates & config",
        items: [
          {
            title: "Config contexts",
            url: "/config-contexts",
            icon: Layers,
            objectType: "configcontext",
          },
          {
            title: "Config bundles",
            url: "/config-bundles",
            icon: FolderArchive,
            objectType: "configbundle",
          },
          {
            title: "Export templates",
            url: "/export-templates",
            icon: GitPullRequestArrow,
            objectType: "exporttemplate",
          },
          {
            title: "Label templates",
            url: "/label-templates",
            icon: Printer,
            objectType: "labeltemplate",
          },
        ],
      },
    ],
  },
  {
    id: "integrations",
    label: "Integrations",
    icon: Webhook,
    bottom: true,
    clusters: [
      {
        label: "Automation",
        items: [
          {
            title: "Scripts",
            url: "/scripts",
            icon: FileCode,
            objectType: "script",
          },
          {
            title: "Automation targets",
            url: "/automation-targets",
            icon: Workflow,
            objectType: "automationtarget",
          },
          {
            title: "Pipelines",
            url: "/pipelines",
            icon: GitBranch,
            objectType: "deploypipeline",
          },
          {
            title: "Deploy runs",
            url: "/deploy-runs",
            icon: Rocket,
            objectType: "automationtarget",
          },
          {
            title: "Config drift",
            url: "/config-drift",
            icon: GitCompareArrows,
            objectType: "device",
          },
        ],
      },
      {
        label: "Connections",
        items: [
          {
            title: "Import",
            url: "/import",
            icon: Upload,
            perm: "import.run",
          },
          {
            title: "Webhooks",
            url: "/webhooks",
            icon: Webhook,
            objectType: "webhook",
          },
          {
            title: "Agent access",
            url: "/agent-access",
            icon: Bot,
            integration: ["ai"],
          },
          {
            title: "Windows servers",
            url: "/windows-servers",
            icon: RefreshCw,
            objectType: "windowsserverconnection",
            integration: ["dhcp", "dns"],
          },
          {
            title: "Virtualization sources",
            url: "/virtualization-sources",
            icon: Cloud,
            objectType: "virtualizationsource",
            integration: ["virtualization"],
          },
          {
            title: "Zabbix",
            url: "/zabbix",
            icon: Activity,
            objectType: "zabbixconnection",
            integration: ["zabbix"],
          },
          {
            title: "PRTG",
            url: "/prtg",
            icon: Activity,
            objectType: "prtgconnection",
            integration: ["prtg"],
          },
          {
            title: "Oxidized",
            url: "/oxidized",
            icon: FileCode,
            objectType: "oxidizedconnection",
            integration: ["oxidized"],
          },
          {
            title: "ServiceNow",
            url: "/servicenow",
            icon: Cloud,
            objectType: "servicenowconnection",
            integration: ["servicenow"],
          },
          {
            title: "Catalyst Center",
            url: "/catalyst",
            icon: Network,
            objectType: "catalystconnection",
            integration: ["catalyst"],
          },
        ],
      },
    ],
  },
]

export const DASHBOARD: SidebarEntry = {
  id: "/",
  title: "Dashboard",
  url: "/",
  icon: LayoutDashboard,
}

export const sectionUrls = (section: SidebarSection) =>
  section.clusters.flatMap((c) => c.items).map((i) => i.url)

/** A single page among the category headers (Dashboard): their height and weight, without a chevron, since there is nothing
 * to fold (#166). The icon rail keeps an ordinary icon button, as headers hide
 * there. */
function PageRow({ entry, active }: { entry: SidebarEntry; active: boolean }) {
  return (
    <SidebarGroup className="py-0">
      <SidebarGroupLabel
        asChild
        className={cn(
          "h-8 rounded-md px-2.5 text-sm font-semibold text-sidebar-foreground hover:bg-sidebar-accent menu-compact:h-6.5",
          active && "bg-sidebar-band hover:bg-sidebar-band"
        )}
      >
        <Link
          to={entry.url as never}
          activeOptions={{ exact: entry.url === "/" }}
          className="flex w-full items-center gap-2 hover:text-foreground"
        >
          <EntryIcon entry={entry} className="size-4 shrink-0 opacity-80" />
          <span className="truncate">{entry.title}</span>
        </Link>
      </SidebarGroupLabel>
      <SidebarGroupContent className="hidden group-data-[collapsible=icon]:block">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild tooltip={entry.title} isActive={active}>
              <Link
                to={entry.url as never}
                activeOptions={{ exact: entry.url === "/" }}
              >
                <EntryIcon entry={entry} />
                <span>{entry.title}</span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarGroupContent>
    </SidebarGroup>
  )
}

/** A section's ⋯, also on a right click: hide it, or move it to the bottom and
 * back where the menu has one. */
export function SectionMenu({
  label,
  open,
  onOpenChange,
  onHide,
  atBottom = false,
  onMove,
  className,
}: {
  label: string
  open: boolean
  onOpenChange: (open: boolean) => void
  onHide: () => void
  atBottom?: boolean
  onMove?: () => void
  /** What brings it into view: the hover of the row it is on. */
  className?: string
}) {
  return (
    <DropdownMenu open={open} onOpenChange={onOpenChange}>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={`${label} menu`}
          className={cn(
            "ml-1 shrink-0 rounded-sm opacity-0 hover:opacity-100 focus-visible:opacity-100",
            className,
            open && "opacity-100"
          )}
        >
          <MoreHorizontal className="size-3.5" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="min-w-44">
        <DropdownMenuItem onClick={onHide}>
          <EyeOff className="size-4" />
          Hide section
        </DropdownMenuItem>
        {onMove && (
          <DropdownMenuItem onClick={onMove}>
            {atBottom ? (
              <ArrowUp className="size-4" />
            ) : (
              <ArrowDown className="size-4" />
            )}
            {atBottom ? "Move up" : "Keep at the bottom"}
          </DropdownMenuItem>
        )}
        <DropdownMenuItem asChild>
          <Link {...toSetting("prefs.sidebar")}>
            <SlidersHorizontal className="size-4" />
            Customize sidebar
          </Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** The mark of the current page, on the line at the pages' left. */
const PAGE_MARK =
  "before:absolute before:inset-y-1 before:w-[3px] before:rounded-full before:bg-sidebar-primary group-data-[collapsible=icon]:before:hidden"

/** A section's pages under their headings, in either menu. */
export function SectionPages({
  section,
  isPage,
  onPick,
  markClassName,
}: {
  section: SidebarSection
  isPage: (url: string) => boolean
  onPick?: () => void
  /** Where the current page's mark goes: on the line at the pages' left. */
  markClassName: string
}) {
  return (
    <>
      {section.clusters.map((cluster, i) => (
        <div key={cluster.label ?? i}>
          {/* Cluster sub-heading. Hidden in the icon-rail (where
                    there's no room for text) and omitted for unlabelled
                    clusters so short sections stay flat. */}
          {cluster.label && (
            <div
              className={cn(
                "px-2 pb-1 text-[11px] font-semibold tracking-[0.05em] text-sidebar-primary uppercase group-data-[collapsible=icon]:hidden menu-compact:pb-0.5",
                i === 0 ? "pt-1 menu-compact:pt-0" : "pt-3 menu-compact:pt-1.5"
              )}
            >
              {cluster.label}
            </div>
          )}
          <SidebarMenu className="gap-0.5 menu-compact:gap-0">
            {cluster.items.map((item) => (
              <SidebarMenuItem
                key={item.id}
                className={cn(
                  isPage(item.url) && markClassName,
                  isPage(item.url) && PAGE_MARK
                )}
              >
                <SidebarMenuButton
                  asChild
                  size="sm"
                  className="h-6.5 text-[13px] menu-compact:h-6"
                  tooltip={item.title}
                  isActive={isPage(item.url)}
                >
                  <Link to={item.url as never} onClick={onPick}>
                    {/* Icon only in the collapsed icon-rail; the expanded
                              list is plain text (category labels carry the icons). */}
                    <EntryIcon
                      entry={item}
                      className="hidden group-data-[collapsible=icon]:block"
                    />
                    <span>{item.title}</span>
                  </Link>
                </SidebarMenuButton>
              </SidebarMenuItem>
            ))}
          </SidebarMenu>
        </div>
      ))}
    </>
  )
}

// A sidebar category group whose label toggles its items open/closed. State
// is lifted to AppSidebar (persisted per browser) so collapse-all/expand-all
// can drive every group at once (#43); reloads keep your arrangement.
function NavGroup({
  label,
  icon: Icon,
  hasActive,
  open,
  onOpenChange,
  onHide,
  action,
  children,
}: {
  label: string
  icon?: React.ComponentType<{ className?: string }>
  hasActive: boolean
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Hide this section from your sidebar (#285). */
  onHide?: () => void
  /** A button before the arrow. */
  action?: React.ReactNode
  children: React.ReactNode
}) {
  const { state } = useSidebar()
  const iconMode = state === "collapsed"
  const [menuOpen, setMenuOpen] = React.useState(false)
  // Reveal on the false→true transition only, so collapsing the group you're
  // currently in sticks until you navigate away and back into it.
  const prevActive = React.useRef(hasActive)
  React.useEffect(() => {
    if (hasActive && !prevActive.current) onOpenChange(true)
    prevActive.current = hasActive
  }, [hasActive, onOpenChange])
  const shown = iconMode || open

  return (
    <SidebarGroup className="py-0">
      {/* Overrides live on SidebarGroupLabel itself: its base classes
          (text-xs, /70 foreground) win the tailwind-merge against anything
          on the inner button, which is why the first pass changed nothing. */}
      {/* Sticky: while you're inside a section's items, its name stays
          pinned at the top of the rail - the next section's header pushes it
          away. The sidebar's own colour, solid, is what items slide under. */}
      <SidebarGroupLabel
        asChild
        className={cn(
          "group/band sticky top-0 z-10 h-8 rounded-md bg-sidebar px-2.5 text-sm font-semibold text-sidebar-foreground hover:bg-sidebar-accent menu-compact:h-6.5",
          // Folded over the current page: the only trace of where you are.
          hasActive && !shown && "bg-sidebar-band hover:bg-sidebar-band"
        )}
      >
        <div
          onContextMenu={
            onHide
              ? (e) => {
                  e.preventDefault()
                  setMenuOpen(true)
                }
              : undefined
          }
        >
          <button
            type="button"
            aria-expanded={shown}
            onClick={() => onOpenChange(!open)}
            className="flex min-w-0 flex-1 items-center gap-2 self-stretch hover:text-foreground"
          >
            {Icon && <Icon className="size-4 shrink-0 opacity-80" />}
            <span className="truncate">{label}</span>
          </button>
          {onHide && (
            <SectionMenu
              label={label}
              open={menuOpen}
              onOpenChange={setMenuOpen}
              onHide={onHide}
              className="group-hover/band:opacity-60"
            />
          )}
          {action}
          <button
            type="button"
            aria-hidden
            tabIndex={-1}
            onClick={() => onOpenChange(!open)}
            className="ml-auto flex shrink-0 items-center self-stretch pl-1"
          >
            <ChevronDown
              className={
                "size-3.5 shrink-0 opacity-60 transition-transform " +
                (shown ? "" : "-rotate-90")
              }
            />
          </button>
        </div>
      </SidebarGroupLabel>
      {/* The pages hang on a quiet line under the category's icon. The
          current one turns its own piece of it primary (NavItem). */}
      {shown && (
        <SidebarGroupContent className="mb-1.5 ml-[17px] w-auto border-l border-sidebar-border pl-2 group-data-[collapsible=icon]:m-0 group-data-[collapsible=icon]:border-0 group-data-[collapsible=icon]:pl-0 menu-compact:mb-0.5">
          {children}
        </SidebarGroupContent>
      )}
    </SidebarGroup>
  )
}

const NAV_GROUPS_KEY = "danbyte-nav-groups"

function loadNavGroups(): Record<string, boolean> {
  if (typeof window === "undefined") return {}
  try {
    const raw = window.localStorage.getItem(NAV_GROUPS_KEY)
    const parsed = raw ? JSON.parse(raw) : {}
    return parsed && typeof parsed === "object" ? parsed : {}
  } catch {
    return {}
  }
}

export function AppSidebar({ ...props }: React.ComponentProps<typeof Sidebar>) {
  // Per-group open state, keyed by label and persisted per browser. A group
  // absent from the map falls back to "open when it holds the active route" -
  // exactly the old per-group default, so first load looks unchanged.
  const [openGroups, setOpenGroups] =
    React.useState<Record<string, boolean>>(loadNavGroups)
  const setGroupsOpen = React.useCallback(
    (patch: Record<string, boolean>) =>
      setOpenGroups((prev) => {
        const next = { ...prev, ...patch }
        try {
          window.localStorage.setItem(NAV_GROUPS_KEY, JSON.stringify(next))
        } catch {
          /* storage full/blocked - state still works for the session */
        }
        return next
      }),
    []
  )
  // "One category open at a time" (#166): the menu's original behaviour,
  // now a personal preference. Opening a group - by hand or by landing on
  // one of its pages - closes every other group.
  const { values: prefs } = useUserPrefs()
  const oneOpen = prefs.nav_one_open === true
  const { spacing } = useMenuLook()
  const pathname = navPath(
    useRouterState({ select: (s) => s.location.pathname })
  )
  // The group that owns the current page stays open even if the user collapsed
  // it. An item matches if its URL is the path or a parent of it.
  const inGroup = (urls: string[]) =>
    urls.some((u) => pathname === u || pathname.startsWith(u + "/"))

  // The menu this user may see, with their personal layout on top (#285):
  // hidden sections/entries dropped, their order applied. Hiding is a menu
  // convenience only - the pages still open by URL.
  const model = useSidebarModel()
  const { layout, save: saveLayout } = useSidebarLayout()
  const visibleSections = listSidebar<SidebarEntry, SidebarSection>(
    model,
    layout
  )
  // Active state for a nav item: its page, or any page nested under it
  // (a device detail keeps Devices lit), but only the most specific entry
  // lights - /planning/calendar is Calendar, not Planning too (#418). Every
  // menu button passes this; the sidebar's data-active styling otherwise
  // never fires.
  const activeUrl = activeNavUrl(pathname, visibleSections.flatMap(sectionUrls))
  const isPage = (u: string) => u === activeUrl
  const hideSection = (section: SidebarSection) => {
    const before = layout
    saveLayout(setHidden(layout, section.id, true))
    toast.success(`${section.label} hidden`, {
      action: { label: "Undo", onClick: () => saveLayout(before) },
    })
  }

  const groupLabels = visibleSections.map((x) => x.label)
  const openGroup = (label: string, open: boolean) =>
    setGroupsOpen(
      open && oneOpen
        ? Object.fromEntries(groupLabels.map((l) => [l, l === label]))
        : { [label]: open }
    )
  const group = (section: SidebarSection) => (
    <NavGroup
      key={section.id}
      label={section.label}
      icon={section.icon}
      hasActive={inGroup(sectionUrls(section))}
      open={openGroups[section.label] ?? inGroup(sectionUrls(section))}
      onOpenChange={(o) => openGroup(section.label, o)}
      onHide={() => hideSection(section)}
    >
      <SectionPages
        section={section}
        isPage={isPage}
        markClassName="before:-left-[10px]"
      />
    </NavGroup>
  )
  return (
    <Sidebar collapsible="icon" {...props}>
      <div className="contents" data-menu-spacing={spacing}>
        {/* Header: tenant switcher.
          Currently a static "Danbyte / Acme Networks" item - when we wire
          /api/tenants/, swap the body of TenantSwitcher to fetch + map. */}
        <SidebarHeader className="menu-compact:gap-0.5 menu-compact:py-1">
          <TenantSwitcher />
          <SiteSwitcher />
        </SidebarHeader>

        <SidebarContent className="gap-1 menu-compact:gap-0.5">
          {/* Collapse/expand every category at once (#43). One state-aware
            button: the label names the action that is available. Hidden in
            the icon rail, where groups are always shown. */}
          {(() => {
            const anyOpen = visibleSections.some(
              (s) => openGroups[s.label] ?? inGroup(sectionUrls(s))
            )
            // Styled exactly like a NavGroup label row, so it reads as part
            // of the list rather than a stray floating link.
            return (
              <SidebarGroup className="py-0.5 group-data-[collapsible=icon]:hidden menu-compact:py-0">
                <SidebarGroupLabel asChild className="menu-compact:h-6">
                  <button
                    type="button"
                    onClick={() =>
                      setGroupsOpen(
                        Object.fromEntries(
                          groupLabels.map((l) => [l, !anyOpen])
                        )
                      )
                    }
                    className="flex w-full items-center gap-2 text-[13px] hover:text-foreground"
                    title={anyOpen ? "Collapse all" : "Expand all"}
                  >
                    {anyOpen ? (
                      <ChevronsDownUp className="size-4 shrink-0 opacity-60" />
                    ) : (
                      <ChevronsUpDown className="size-4 shrink-0 opacity-60" />
                    )}
                    <span>{anyOpen ? "Collapse all" : "Expand all"}</span>
                  </button>
                </SidebarGroupLabel>
              </SidebarGroup>
            )
          })()}
          <FavoritesSection
            open={openGroups[FAVORITES_KEY] ?? true}
            onOpenChange={(o) => setGroupsOpen({ [FAVORITES_KEY]: o })}
          />

          {/* Dashboard sits above the grouped sections. It is a single page,
            not a category, but it looks like the category headers (#166) -
            same height and weight - without a chevron, since there is
            nothing to fold. The icon rail keeps an ordinary icon button, as
            headers hide there. */}
          <PageRow entry={DASHBOARD} active={pathname === "/"} />

          {/* Core, plugin-contributed (server-driven) and Admin sections, all
            RBAC-gated in useSidebarModel and laid out by the user. */}
          {visibleSections.map(group)}
        </SidebarContent>

        {/* Footer: just the signed-in user - Preferences / Settings / Docs all
          live in its popover now, so the nav stays focused on data pages. */}
        <SidebarFooter className="menu-compact:py-1">
          <SidebarMenu className="gap-0.5 menu-compact:gap-0">
            <SidebarMenuItem>
              <UserMenu />
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>

        <SidebarRail />
      </div>
    </Sidebar>
  )
}

// Sentinel for "no parent folder" - the Select primitive disallows an empty
// SelectItem value, so it maps back to null on change.
const ROOT = "__root__"

/** Where the list menu keeps whether Favorites is open, next to the sections. */
const FAVORITES_KEY = "favorites"

/** The name over a section's pages in the side panel. */
export const PANEL_HEADING =
  "sticky top-0 z-10 flex h-12 items-center gap-1 bg-sidebar pr-7 pl-2 menu-compact:h-10"

/** Favorites as a section like the others: folded with `open` in the list menu,
 * under the side panel's heading without. */
export function FavoritesSection({
  open: shown,
  onOpenChange,
}: {
  open?: boolean
  onOpenChange?: (open: boolean) => void
}) {
  const {
    bookmarks,
    folders,
    add,
    update,
    remove,
    addFolder,
    updateFolder,
    removeFolder,
  } = useBookmarks()
  const [open, setOpen] = React.useState(false)
  const [folderName, setFolderName] = React.useState("")
  const [label, setLabel] = React.useState("")
  const [url, setUrl] = React.useState("")

  const location = useLocation()
  const active = activeFavorite(
    location.pathname,
    location.searchStr,
    bookmarks.map((b) => b.url)
  )
  const rootFolders = folders.filter((f) => !f.parent)
  const rootBookmarks = bookmarks.filter((b) => !b.folder)
  const byParent = React.useMemo(() => {
    const map = new Map<string | null, BookmarkFolder[]>()
    for (const folder of folders) {
      const key = folder.parent ?? null
      map.set(key, [...(map.get(key) ?? []), folder])
    }
    return map
  }, [folders])
  const byFolder = React.useMemo(() => {
    const map = new Map<string | null, BookmarkRow[]>()
    for (const bookmark of bookmarks) {
      const key = bookmark.folder ?? null
      map.set(key, [...(map.get(key) ?? []), bookmark])
    }
    return map
  }, [bookmarks])

  const createFolder = () => {
    const name = folderName.trim()
    if (!name) return
    addFolder.mutate({ name }, { onSuccess: () => setFolderName("") })
  }
  const createBookmark = () => {
    const cleanUrl = url.trim()
    const cleanLabel = label.trim() || cleanUrl
    if (!cleanUrl || !cleanLabel) return
    add.mutate(
      { label: cleanLabel, url: cleanUrl },
      {
        onSuccess: () => {
          setLabel("")
          setUrl("")
        },
      }
    )
  }

  const manage = (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label="Manage favorites"
          className="ml-1 shrink-0 rounded-sm opacity-60 hover:opacity-100 focus-visible:opacity-100"
          onClick={() => setOpen(true)}
        >
          <Plus className="size-3.5" />
        </button>
      </TooltipTrigger>
      <TooltipContent side="right">Manage favorites</TooltipContent>
    </Tooltip>
  )
  const pages = (
    <SidebarMenu className="gap-0.5 menu-compact:gap-0">
      {rootBookmarks.map((b) => (
        <FavoriteRow
          key={b.id}
          bookmark={b}
          active={b.url === active}
          markClassName={onOpenChange ? undefined : "before:-left-2"}
        />
      ))}
      {rootFolders.map((f) => (
        <FavoriteFolder
          key={f.id}
          folder={f}
          active={active}
          byParent={byParent}
          byFolder={byFolder}
        />
      ))}
      {rootFolders.length + rootBookmarks.length === 0 && (
        <li className="flex h-6.5 items-center px-2 text-[13px] text-muted-foreground group-data-[collapsible=icon]:hidden menu-compact:h-6">
          No favorites
        </li>
      )}
    </SidebarMenu>
  )
  return (
    <>
      {onOpenChange ? (
        <NavGroup
          label="Favorites"
          icon={Bookmark}
          hasActive={false}
          open={shown ?? true}
          onOpenChange={onOpenChange}
          action={manage}
        >
          {pages}
        </NavGroup>
      ) : (
        <div className="px-2">
          <div className={PANEL_HEADING}>
            <h2 className="min-w-0 truncate text-sm font-semibold">
              Favorites
            </h2>
            <span className="ml-auto flex">{manage}</span>
          </div>
          {pages}
        </div>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="lg">
          <DialogHeader>
            <DialogTitle>Manage favorites</DialogTitle>
          </DialogHeader>
          <div className="flex flex-col gap-5">
            <section className="space-y-2">
              <h3 className="text-[11px] font-semibold tracking-[0.04em] text-muted-foreground uppercase">
                New folder
              </h3>
              <div className="flex items-center gap-2">
                <Input
                  value={folderName}
                  onChange={(e) => setFolderName(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && createFolder()}
                  placeholder="Folder name"
                  className="h-8"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={!folderName.trim()}
                  onClick={createFolder}
                >
                  Add folder
                </Button>
              </div>
            </section>

            <section className="space-y-2">
              <h3 className="text-[11px] font-semibold tracking-[0.04em] text-muted-foreground uppercase">
                New favorite
              </h3>
              <div className="space-y-2">
                <Input
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder="Label (e.g. Active prefixes)"
                  className="h-8"
                />
                <div className="flex items-center gap-2">
                  <Input
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && createBookmark()}
                    placeholder="/prefixes?status=active"
                    className="h-8 font-mono text-xs"
                  />
                  <Button
                    type="button"
                    size="sm"
                    disabled={!url.trim()}
                    onClick={createBookmark}
                  >
                    Add
                  </Button>
                </div>
              </div>
            </section>

            {(folders.length > 0 || bookmarks.length > 0) && (
              <section className="space-y-2">
                <h3 className="text-[11px] font-semibold tracking-[0.04em] text-muted-foreground uppercase">
                  Organise
                </h3>
                <div className="max-h-72 overflow-auto rounded-lg border border-border">
                  {[...folders]
                    .sort((a, b) => naturalCompare(a.name, b.name))
                    .map((folder) => (
                      <div
                        key={folder.id}
                        className="flex items-center gap-2 border-b border-border px-3 py-2 last:border-b-0"
                      >
                        <Folder className="size-4 text-muted-foreground" />
                        <span className="min-w-0 flex-1 truncate text-sm">
                          {folder.name}
                        </span>
                        <Select
                          value={folder.parent ?? ROOT}
                          onValueChange={(v) =>
                            updateFolder.mutate({
                              id: folder.id,
                              parent: v === ROOT ? null : v,
                            })
                          }
                        >
                          <SelectTrigger
                            aria-label={`${folder.name} parent folder`}
                            className="h-8 w-32 text-xs"
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value={ROOT}>Root</SelectItem>
                            {folders
                              .filter((f) => f.id !== folder.id)
                              .map((f) => (
                                <SelectItem key={f.id} value={f.id}>
                                  {f.name}
                                </SelectItem>
                              ))}
                          </SelectContent>
                        </Select>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          title="Delete folder"
                          onClick={() => removeFolder.mutate(folder.id)}
                        >
                          <Trash2 />
                        </Button>
                      </div>
                    ))}
                  {[...bookmarks]
                    .sort((a, b) => naturalCompare(a.label, b.label))
                    .map((bookmark) => (
                      <div
                        key={bookmark.id}
                        className="flex items-center gap-2 border-b border-border px-3 py-2 last:border-b-0"
                      >
                        <Bookmark className="size-4 text-muted-foreground" />
                        <span className="min-w-0 flex-1 truncate text-sm">
                          {bookmark.label}
                        </span>
                        <Select
                          value={bookmark.folder ?? ROOT}
                          onValueChange={(v) =>
                            update.mutate({
                              id: bookmark.id,
                              folder: v === ROOT ? null : v,
                            })
                          }
                        >
                          <SelectTrigger
                            aria-label={`${bookmark.label} folder`}
                            className="h-8 w-32 text-xs"
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value={ROOT}>Root</SelectItem>
                            {folders.map((f) => (
                              <SelectItem key={f.id} value={f.id}>
                                {f.name}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          title="Delete favorite"
                          onClick={() => remove.mutate(bookmark.id)}
                        >
                          <Trash2 />
                        </Button>
                      </div>
                    ))}
                </div>
              </section>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </>
  )
}

const FAVORITE_ROW = "h-6.5 text-[13px] menu-compact:h-6"

/** The icon of the menu's page a favorite is on, for the icon rail. */
function favoriteIcon(url: string): NavItem["icon"] {
  const items = sections.flatMap((s) => s.clusters.flatMap((c) => c.items))
  const page = activeNavUrl(
    url.split(/[?#]/)[0],
    items.map((i) => i.url)
  )
  return items.find((i) => i.url === page)?.icon ?? Bookmark
}

function FavoriteRow({
  bookmark,
  active,
  markClassName = "before:-left-[10px]",
}: {
  bookmark: BookmarkRow
  active: boolean
  markClassName?: string
}) {
  const away = /^https?:\/\//.test(bookmark.url)
  const Icon = away ? ExternalLink : favoriteIcon(bookmark.url)
  const inside = (
    <>
      <Icon className="hidden group-data-[collapsible=icon]:block" />
      <TruncatedText>{bookmark.label}</TruncatedText>
    </>
  )
  return (
    <SidebarMenuItem className={cn(active && [PAGE_MARK, markClassName])}>
      {/* The link itself, not a component around it: the button hands its looks
          to its child. */}
      <SidebarMenuButton
        asChild
        size="sm"
        className={FAVORITE_ROW}
        tooltip={bookmark.label}
        isActive={active}
      >
        {away ? (
          <a href={bookmark.url} target="_blank" rel="noreferrer">
            {inside}
          </a>
        ) : (
          <Link to={bookmark.url as never}>{inside}</Link>
        )}
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}

const FAVORITE_FOLDERS_KEY = "danbyte-favorite-folders"

function openFavoriteFolders(): string[] {
  if (typeof window === "undefined") return []
  try {
    const ids: unknown = JSON.parse(
      window.localStorage.getItem(FAVORITE_FOLDERS_KEY) ?? "[]"
    )
    return Array.isArray(ids) ? ids : []
  } catch {
    return []
  }
}

function FavoriteFolder({
  folder,
  active,
  byParent,
  byFolder,
}: {
  folder: BookmarkFolder
  /** The address of the favorite somebody is on. */
  active: string | null
  byParent: Map<string | null, BookmarkFolder[]>
  byFolder: Map<string | null, BookmarkRow[]>
}) {
  const { state } = useSidebar()
  const [open, setOpen] = React.useState(() =>
    openFavoriteFolders().includes(folder.id)
  )
  const toggle = () => {
    const others = openFavoriteFolders().filter((id) => id !== folder.id)
    try {
      window.localStorage.setItem(
        FAVORITE_FOLDERS_KEY,
        JSON.stringify(open ? others : [...others, folder.id])
      )
    } catch {
      /* storage full/blocked - it still opens */
    }
    setOpen(!open)
  }
  const inside = (
    <>
      {(byFolder.get(folder.id) ?? []).map((bookmark) => (
        <FavoriteRow
          key={bookmark.id}
          bookmark={bookmark}
          active={bookmark.url === active}
        />
      ))}
      {(byParent.get(folder.id) ?? []).map((child) => (
        <FavoriteFolder
          key={child.id}
          folder={child}
          active={active}
          byParent={byParent}
          byFolder={byFolder}
        />
      ))}
    </>
  )
  // The icon rail has no room for folders: what is in them, one by one.
  if (state === "collapsed") return inside
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        type="button"
        size="sm"
        className={FAVORITE_ROW}
        aria-expanded={open}
        onClick={toggle}
      >
        <TruncatedText>{folder.name}</TruncatedText>
        <ChevronDown
          className={cn(
            "ml-auto size-3! shrink-0 opacity-60 transition-transform",
            !open && "-rotate-90"
          )}
        />
      </SidebarMenuButton>
      {open && (
        <SidebarMenuSub className="mr-0 ml-2 gap-0.5 pr-0 pl-2 menu-compact:gap-0">
          {inside}
        </SidebarMenuSub>
      )}
    </SidebarMenuItem>
  )
}

// ─── Tenant switcher ──────────────────────────────────────────────────────

export function TenantSwitcher({ narrow = false }: { narrow?: boolean }) {
  const list = useQuery({
    queryKey: ["tenants-picker"],
    queryFn: () => apiAll<TenantPicker>("/api/tenants/?picker=1"),
    staleTime: 5 * 60_000,
  })
  const active = useQuery({
    queryKey: ["tenant-active"],
    queryFn: () => api<TenantPicker | { id: null }>("/api/tenants/active/"),
    staleTime: 60_000,
  })
  const switchMutation = useSwitchTenant()

  const tenants = list.data?.results ?? []
  const activeTenant: TenantPicker | null =
    active.data && "id" in active.data && active.data.id
      ? (active.data as TenantPicker)
      : (tenants[0] ?? null)

  return (
    <SidebarMenu className="gap-0.5 menu-compact:gap-0">
      <SidebarMenuItem>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <SidebarMenuButton
              size="lg"
              className={cn(
                "data-[state=open]:bg-sidebar-accent data-[state=open]:text-sidebar-accent-foreground menu-compact:h-10 menu-compact:py-1",
                // The side panel's first column: the room goes to the name.
                narrow &&
                  "gap-1.5 px-1 group-data-[collapsible=icon]:justify-center"
              )}
            >
              <TenantTile tenant={activeTenant} size="lg" />
              <div className="grid min-w-0 flex-1 text-left text-sm leading-tight">
                <TruncatedText className="font-medium">
                  {activeTenant?.name ?? "No tenant"}
                </TruncatedText>
                <span className="truncate text-xs text-muted-foreground">
                  {activeTenant?.slug ?? "select one to begin"}
                </span>
              </div>
              <ChevronsUpDown className="ml-auto" />
            </SidebarMenuButton>
          </DropdownMenuTrigger>
          <DropdownMenuContent
            className="w-(--radix-dropdown-menu-trigger-width) min-w-56 rounded-lg"
            align="start"
            sideOffset={4}
          >
            <DropdownMenuLabel className="text-xs text-muted-foreground">
              Switch tenant
            </DropdownMenuLabel>
            {tenants.length === 0 && (
              <DropdownMenuItem
                disabled
                className="gap-2 p-2 text-xs text-muted-foreground"
              >
                No tenants - create one in Tenants
              </DropdownMenuItem>
            )}
            {tenants.map((t) => {
              const isActive = activeTenant?.id === t.id
              return (
                <DropdownMenuItem
                  key={t.id}
                  disabled={!t.is_active || switchMutation.isPending}
                  onClick={() => switchMutation.mutate({ id: t.id })}
                  className="gap-2 p-2"
                >
                  <TenantTile tenant={t} />
                  <div className="flex flex-1 flex-col leading-tight">
                    <span className="text-sm">{t.name}</span>
                    <span className="font-mono text-[11px] text-muted-foreground">
                      {t.slug}
                    </span>
                  </div>
                  {isActive && (
                    <span className="text-[10px] text-muted-foreground">
                      active
                    </span>
                  )}
                </DropdownMenuItem>
              )
            })}
            <DropdownMenuSeparator />
            <DropdownMenuItem asChild className="gap-2 p-2">
              <Link to="/tenants">Manage tenants</Link>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}

// ─── Signed-in user (bottom) ─────────────────────────────────────────────

export function UserMenu() {
  const { me, canManageDeployment } = useMe()
  const door = settingsDoor(useSettingsScopes())
  const qc = useQueryClient()
  const navigate = useNavigate()
  const name = me.username || "Account"
  const email = me.email || ""

  // Running Danbyte version - a neat footer in the menu. system/info is
  // users.manage-gated, so only show it to those who can see it.
  const info = useQuery({
    queryKey: ["system-info"],
    queryFn: () => api<SystemInfo>("/api/system/info/"),
    enabled: canManageDeployment,
    staleTime: 60 * 60_000,
    retry: false,
  })

  const logout = useMutation({
    mutationFn: () => {
      // The server ends them too; here at once, with what they show.
      closeAllTerminals()
      return auth.logout()
    },
    onSuccess: async () => {
      signedOut()
      // Drop every cached query so the next account in this browser can't be
      // served the previous user's data (cross-account cache leak).
      qc.clear()
      await qc.invalidateQueries({ queryKey: ["me"] })
      navigate({ to: "/login", search: { redirect: undefined }, replace: true })
    },
    onError: (err) => apiErrorToast(err),
  })

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <SidebarMenuButton
          size="lg"
          className="data-[state=open]:bg-sidebar-accent data-[state=open]:text-sidebar-accent-foreground menu-compact:h-10 menu-compact:py-1"
        >
          <UserAvatar
            name={me.display_name || name}
            avatar={me.avatar}
            id={me.id}
            size="lg"
          />
          <div className="grid flex-1 text-left text-sm leading-tight">
            <span className="truncate font-medium">{name}</span>
            {email && <span className="truncate text-xs">{email}</span>}
          </div>
          <ChevronsUpDown className="ml-auto size-4" />
        </SidebarMenuButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        className="w-(--radix-dropdown-menu-trigger-width) min-w-56 rounded-lg"
        align="end"
        sideOffset={4}
      >
        <DropdownMenuLabel className="font-normal">
          <div className="flex flex-col">
            <span className="text-sm font-medium">{name}</span>
            {email && (
              <span className="text-xs text-muted-foreground">{email}</span>
            )}
          </div>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {me.id !== undefined && (
          <DropdownMenuItem asChild>
            <Link to="/people/$id" params={{ id: String(me.id) }}>
              <CircleUserRound className="size-4" />
              Your page
            </Link>
          </DropdownMenuItem>
        )}
        <DropdownMenuItem asChild>
          <Link to="/preferences">
            <SlidersHorizontal className="size-4" />
            Preferences
          </Link>
        </DropdownMenuItem>
        {door.key !== "preferences" && (
          <DropdownMenuItem asChild>
            <Link to={door.to}>
              <SettingsIcon className="size-4" />
              Settings
            </Link>
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={openGettingStarted}>
          <ListChecks className="size-4" />
          Getting started
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => openWhatsNew()}>
          <Sparkles className="size-4" />
          What&rsquo;s new
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <a href={docsUrl()} target="_blank" rel="noreferrer">
            <BookOpen className="size-4" />
            Docs
            <ExternalLink className="ml-auto size-3.5 opacity-50" />
          </a>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onClick={() => logout.mutate()}
          disabled={logout.isPending}
        >
          <LogOut className="size-4" />
          Sign out
        </DropdownMenuItem>
        {info.data?.version && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem asChild className="cursor-default">
              <Link
                to="/settings/updates"
                className="justify-between text-[11px] text-muted-foreground"
              >
                <span>Danbyte version</span>
                <span className="font-mono">{info.data.version}</span>
              </Link>
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
