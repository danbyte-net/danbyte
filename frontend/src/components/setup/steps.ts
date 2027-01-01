import {
  Blocks,
  Boxes,
  Building2,
  CircleCheck,
  Globe,
  Hand,
  LayoutGrid,
  UsersRound,
} from "lucide-react"
import type { LucideIcon } from "lucide-react"

import { ApiError, firstErrorText } from "@/lib/api"
import type {
  LibraryPack,
  SetupState,
  SetupStep,
  SiteAccessRequest,
  SiteAccessSee,
} from "@/lib/api"
import type { IntegrationSettings } from "@/components/settings/integration-catalog"
import {
  NO_DIRECTORY,
  directoryRequest,
} from "@/components/site-access/site-access"
import type { DirectoryDraft } from "@/components/site-access/site-access"
import type { MenuStyle } from "@/lib/menu-look"

/** The rail label, the pane title and its one line, per step. */
export const STEP_META: Record<
  SetupStep,
  { label: string; title: string; line: string; icon: LucideIcon }
> = {
  welcome: {
    label: "Welcome",
    title: "Welcome to Danbyte",
    line: "About two minutes. Skip anything; it all stays in Settings.",
    icon: Hand,
  },
  connectivity: {
    label: "Connectivity",
    title: "How does this install reach the internet?",
    line: "Offline turns off update checks and library downloads.",
    icon: Globe,
  },
  use: {
    label: "Use",
    title: "What will you use Danbyte for?",
    line: "Pick any. It only shapes your getting-started list.",
    icon: LayoutGrid,
  },
  site: {
    label: "First site",
    title: "Add your first site",
    line: "A datacenter, an office or a rack room.",
    icon: Building2,
  },
  access: {
    label: "Site access",
    title: "Who manages your sites?",
    line: "Local IT gets a group per site. You add the people later.",
    icon: UsersRound,
  },
  library: {
    label: "Device library",
    title: "Install device types",
    line: "Packs install in the background while you carry on.",
    icon: Boxes,
  },
  integrations: {
    label: "Integrations",
    title: "Turn on integrations",
    line: "Connections are set up on each one's page afterwards.",
    icon: Blocks,
  },
  done: {
    label: "Done",
    title: "You're set",
    line: "Here's what's next.",
    icon: CircleCheck,
  },
}

/** The library's starter bundle, preselected when it isn't installed. */
export const STARTER_BUNDLE = "danbyte-starter"

export type Theme = "light" | "dark" | "system"

/** Everything the wizard collects, step by step. Saved per step. */
export interface SetupDraft {
  online: boolean
  autoUpdate: boolean
  interests: string[]
  netboxImport: boolean
  /** What the Welcome step was told to look like, in this run. */
  look: { theme?: Theme; menu?: MenuStyle }
  siteName: string
  siteCode: string
  locationName: string
  /** The site this wizard run created, so going back and on again doesn't
   * add a second one. */
  createdSite: { id: string; name: string; code?: string } | null
  createdLocation: string | null
  siteAccess: "one" | "local"
  see: SiteAccessSee
  headOffice: boolean
  /** A directory or SSO group per site group, made with it. */
  directory: DirectoryDraft
  /** The groups this run made, for the summary. */
  madeGroups: string[]
  packs: string[]
  /** Library ids already sent, mapped to the pack row each one started. */
  startedPacks: Record<string, string>
  integrations: Partial<IntegrationSettings>
}

export function initialDraft(state: SetupState | undefined): SetupDraft {
  return {
    online: state?.deployment?.online ?? true,
    autoUpdate: state?.deployment?.auto_update_enabled ?? false,
    interests: state?.tenant?.interests ?? [],
    netboxImport: state?.tenant?.netbox_import ?? false,
    look: {},
    siteName: "",
    siteCode: "",
    locationName: "",
    createdSite: null,
    createdLocation: null,
    siteAccess: state?.tenant?.site_access ? "local" : "one",
    see: state?.tenant?.site_access ?? "all",
    headOffice: false,
    directory: NO_DIRECTORY,
    madeGroups: [],
    packs: [],
    startedPacks: {},
    integrations: {},
  }
}

/** The `/api/setup/` body a step saves, or null when it saves nothing
 * there (unchanged, or the step writes elsewhere). */
export function setupPatch(
  step: SetupStep,
  draft: SetupDraft,
  state: SetupState | undefined,
  /** How it looks to the person now. */
  shown?: { theme: Theme; menu: MenuStyle }
): Record<string, unknown> | null {
  if (step === "welcome" && state?.deployment) {
    // The first run sets the look of every new user, as the cards show it. A
    // later run only what was picked in it.
    const d = state.deployment
    const look = d.completed_at ? draft.look : { ...shown, ...draft.look }
    const patch: Record<string, unknown> = {}
    if (look.theme && look.theme !== d.default_theme)
      patch.default_theme = look.theme
    if (look.menu && look.menu !== d.default_menu_style)
      patch.default_menu_style = look.menu
    return Object.keys(patch).length ? patch : null
  }
  if (step === "connectivity" && state?.deployment) {
    const d = state.deployment
    const patch: Record<string, unknown> = {}
    if (draft.online !== d.online) patch.online = draft.online
    const auto = draft.online && draft.autoUpdate
    if (draft.online && auto !== d.auto_update_enabled)
      patch.auto_update_enabled = auto
    return Object.keys(patch).length ? patch : null
  }
  if (step === "use" && state?.tenant) {
    const same =
      draft.interests.length === state.tenant.interests.length &&
      draft.interests.every((i) => state.tenant!.interests.includes(i))
    return same ? null : { interests: draft.interests }
  }
  if (step === "integrations" && state?.tenant) {
    return draft.netboxImport !== state.tenant.netbox_import
      ? { netbox_import: draft.netboxImport }
      : null
  }
  return null
}

/** What the Site access step asks for, or null when it changes nothing: one
 * IT team in a tenant that never chose local IT. */
export function siteAccessRequest(
  draft: SetupDraft,
  state: SetupState | undefined
): SiteAccessRequest | null {
  if (draft.siteAccess === "local") {
    const directory = directoryRequest(draft.directory)
    return {
      sites: "all",
      see: draft.see,
      head_office: draft.headOffice,
      ...(directory ? { directory } : {}),
    }
  }
  return state?.tenant?.site_access ? { mode: "one" } : null
}

/** The integration switches the draft changes, against what is stored. */
export function integrationsPatch(
  draft: SetupDraft,
  current: IntegrationSettings | undefined
): Partial<IntegrationSettings> | null {
  if (!current) return null
  const patch: Partial<IntegrationSettings> = {}
  for (const [k, v] of Object.entries(draft.integrations)) {
    const key = k as keyof IntegrationSettings
    if (typeof v === "boolean" && v !== current[key]) patch[key] = v
  }
  return Object.keys(patch).length ? patch : null
}

/** Library ids still to send: picked, not already started. */
export function packsToStart(draft: SetupDraft): string[] {
  return draft.packs.filter((id) => !(id in draft.startedPacks))
}

/** The packs preselected in the library list: the starter bundle when the
 * tenant doesn't have it yet. */
export function defaultPacks(packs: LibraryPack[]): string[] {
  const starter = packs.find((p) => p.id === STARTER_BUNDLE)
  return starter && starter.status === "not_installed" && !starter.refused
    ? [starter.id]
    : []
}

/** Packs a picked bundle already brings, so they can't be picked twice. */
export function coveredByBundle(
  picked: string[],
  packs: LibraryPack[]
): Set<string> {
  const out = new Set<string>()
  for (const p of packs)
    if (p.kind === "bundle" && picked.includes(p.id))
      for (const id of p.includes) out.add(id)
  return out
}

/** Library rows matching a search, bundles first, then by name. */
export function filterPacks(packs: LibraryPack[], q: string): LibraryPack[] {
  const needle = q.trim().toLowerCase()
  return packs
    .filter(
      (p) =>
        !needle ||
        p.name.toLowerCase().includes(needle) ||
        p.id.includes(needle) ||
        p.description.toLowerCase().includes(needle)
    )
    .sort(
      (a, b) =>
        (a.kind === "bundle" ? 0 : 1) - (b.kind === "bundle" ? 0 : 1) ||
        a.name.localeCompare(b.name)
    )
}

/** A 400's field errors as one message per field, keys prefixed. */
export function fieldErrorsOf(
  err: unknown,
  prefix = ""
): Record<string, string> | null {
  if (!(err instanceof ApiError) || err.status !== 400) return null
  if (!err.body || typeof err.body !== "object") return null
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(err.body as Record<string, unknown>)) {
    out[prefix + k] = firstErrorText(v) ?? String(v)
  }
  return out
}

/** "2 of 6" for the rail and the narrow progress row: the steps between
 * Welcome and Done. */
export function progressOf(steps: SetupStep[], index: number) {
  const inner = steps.filter((s) => s !== "welcome" && s !== "done")
  const step = steps[index]
  const at =
    step === "welcome"
      ? 0
      : step === "done"
        ? inner.length
        : inner.indexOf(step) + 1
  return {
    at,
    total: inner.length,
    pct: inner.length ? Math.round((at / inner.length) * 100) : 100,
  }
}

export function stepState(
  i: number,
  index: number
): "done" | "current" | "upcoming" {
  return i < index ? "done" : i === index ? "current" : "upcoming"
}
