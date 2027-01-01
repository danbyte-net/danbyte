import { describe, expect, it } from "vitest"

import { ApiError } from "@/lib/api"
import type { LibraryPack, SetupState } from "@/lib/api"

import {
  STARTER_BUNDLE,
  coveredByBundle,
  defaultPacks,
  fieldErrorsOf,
  filterPacks,
  initialDraft,
  integrationsPatch,
  packsToStart,
  progressOf,
  setupPatch,
  siteAccessRequest,
  stepState,
} from "./steps"

// The wizard's step logic: what each step saves, what the library step
// preselects, and the progress the rail shows.

const STATE: SetupState = {
  auto_open: "deployment",
  steps: [
    "welcome",
    "connectivity",
    "use",
    "site",
    "library",
    "integrations",
    "done",
  ],
  deployment: {
    completed_at: null,
    online: true,
    auto_update_enabled: false,
    default_theme: "system",
    default_menu_style: "standard",
  },
  tenant: {
    dismissed: false,
    has_sites: false,
    interests: ["ipam"],
    netbox_import: false,
    site_access: null,
  },
  interest_choices: [],
}

function pack(id: string, patch: Partial<LibraryPack> = {}): LibraryPack {
  return {
    id,
    kind: "pack",
    name: id,
    description: "",
    version: "1.0.0",
    license: "",
    author: "",
    requires: [],
    includes: [],
    counts: {},
    types: 1,
    size: null,
    installed_version: null,
    status: "not_installed",
    min_danbyte: "",
    refused: "",
    ...patch,
  }
}

describe("initialDraft", () => {
  it("fills from the server so a re-run shows current values", () => {
    const d = initialDraft(STATE)
    expect(d.online).toBe(true)
    expect(d.interests).toEqual(["ipam"])
    expect(d.packs).toEqual([])
  })
  it("has safe defaults before the state loads", () => {
    expect(initialDraft(undefined).online).toBe(true)
  })
})

describe("setupPatch", () => {
  const shown = { theme: "dark", menu: "standard" } as const
  const welcome = (completed_at: string | null, look = {}) =>
    setupPatch(
      "welcome",
      { ...initialDraft(STATE), look },
      { ...STATE, deployment: { ...STATE.deployment!, completed_at } },
      shown
    )
  it("the first run sets the look of new users as it is shown", () => {
    expect(welcome(null)).toEqual({ default_theme: "dark" })
    expect(welcome(null, { menu: "side" })).toEqual({
      default_theme: "dark",
      default_menu_style: "side",
    })
  })
  it("a later run only sets what is picked in it", () => {
    expect(welcome("2026-12-01")).toBeNull()
    expect(welcome("2026-12-01", { menu: "side" })).toEqual({
      default_menu_style: "side",
    })
  })
  it("the look of somebody else's is their own", () => {
    const d = { ...initialDraft(STATE), look: { menu: "side" as const } }
    expect(
      setupPatch("welcome", d, { ...STATE, deployment: null }, shown)
    ).toBeNull()
  })
  it("saves nothing when the step is unchanged", () => {
    const d = initialDraft(STATE)
    expect(setupPatch("connectivity", d, STATE)).toBeNull()
    expect(setupPatch("use", d, STATE)).toBeNull()
    expect(setupPatch("integrations", d, STATE)).toBeNull()
    expect(setupPatch("site", d, STATE)).toBeNull()
  })
  it("offline sends only the airgap switch", () => {
    const d = { ...initialDraft(STATE), online: false, autoUpdate: true }
    expect(setupPatch("connectivity", d, STATE)).toEqual({ online: false })
  })
  it("online with automatic updates", () => {
    const d = { ...initialDraft(STATE), autoUpdate: true }
    expect(setupPatch("connectivity", d, STATE)).toEqual({
      auto_update_enabled: true,
    })
  })
  it("skips the deployment for a user without it", () => {
    const d = { ...initialDraft(STATE), online: false }
    expect(
      setupPatch("connectivity", d, { ...STATE, deployment: null })
    ).toBeNull()
  })
  it("interests and the NetBox card", () => {
    const d = {
      ...initialDraft(STATE),
      interests: ["racks"],
      netboxImport: true,
    }
    expect(setupPatch("use", d, STATE)).toEqual({ interests: ["racks"] })
    expect(setupPatch("integrations", d, STATE)).toEqual({
      netbox_import: true,
    })
  })
})

describe("siteAccessRequest", () => {
  it("one IT team is the default and asks for nothing", () => {
    const d = initialDraft(STATE)
    expect(d.siteAccess).toBe("one")
    expect(siteAccessRequest(d, STATE)).toBeNull()
  })
  it("local IT covers every site", () => {
    const d = { ...initialDraft(STATE), siteAccess: "local" as const }
    expect(siteAccessRequest(d, STATE)).toEqual({
      sites: "all",
      see: "all",
      head_office: false,
    })
  })
  it("sends the typed directory groups with local IT", () => {
    const d = {
      ...initialDraft(STATE),
      siteAccess: "local" as const,
      directory: { source: "ldap", groups: { n: "CN=N,DC=a", s: "" } },
    }
    expect(siteAccessRequest(d, STATE)).toEqual({
      sites: "all",
      see: "all",
      head_office: false,
      directory: { source: "ldap", groups: { n: "CN=N,DC=a" } },
    })
  })
  it("starts from the tenant's choice and can forget it", () => {
    const chosen: SetupState = {
      ...STATE,
      tenant: { ...STATE.tenant!, site_access: "own" },
    }
    const d = initialDraft(chosen)
    expect([d.siteAccess, d.see]).toEqual(["local", "own"])
    expect(siteAccessRequest({ ...d, siteAccess: "one" }, chosen)).toEqual({
      mode: "one",
    })
  })
})

describe("integrationsPatch", () => {
  const current = {
    dhcp_sync_enabled: false,
    dns_sync_enabled: false,
    virt_proxmox_enabled: true,
    virt_vcenter_enabled: false,
    virt_vcloud_enabled: false,
    virt_datalix_enabled: false,
    virt_azure_enabled: false,
    ai_access_enabled: false,
    ai_writes_enabled: false,
    ai_chat_enabled: false,
    zabbix_enabled: false,
    prtg_enabled: false,
    oxidized_enabled: false,
    discovery_enabled: false,
    servicenow_enabled: false,
    catalyst_enabled: false,
  }
  it("sends only the switches that changed", () => {
    const d = {
      ...initialDraft(STATE),
      integrations: { virt_proxmox_enabled: true, zabbix_enabled: true },
    }
    expect(integrationsPatch(d, current)).toEqual({ zabbix_enabled: true })
    expect(integrationsPatch(initialDraft(STATE), current)).toBeNull()
    expect(integrationsPatch(d, undefined)).toBeNull()
  })
})

describe("library", () => {
  it("preselects the starter bundle only when it is not installed", () => {
    const starter = pack(STARTER_BUNDLE, { kind: "bundle" })
    expect(defaultPacks([pack("a"), starter])).toEqual([STARTER_BUNDLE])
    expect(defaultPacks([{ ...starter, status: "installed" }])).toEqual([])
    expect(defaultPacks([{ ...starter, refused: "Too old" }])).toEqual([])
    expect(defaultPacks([pack("a")])).toEqual([])
  })
  it("knows what a picked bundle covers", () => {
    const b = pack("b", { kind: "bundle", includes: ["x", "y"] })
    expect([...coveredByBundle(["b"], [b, pack("x")])]).toEqual(["x", "y"])
    expect(coveredByBundle([], [b]).size).toBe(0)
  })
  it("does not send a pack twice", () => {
    const d = {
      ...initialDraft(STATE),
      packs: ["a", "b"],
      startedPacks: { a: "row-1" },
    }
    expect(packsToStart(d)).toEqual(["b"])
  })
  it("searches and lists bundles first", () => {
    const rows = [
      pack("zeta"),
      pack("alpha"),
      pack("bun", { kind: "bundle", name: "Bun" }),
    ]
    expect(filterPacks(rows, "").map((p) => p.id)).toEqual([
      "bun",
      "alpha",
      "zeta",
    ])
    expect(filterPacks(rows, "ALP").map((p) => p.id)).toEqual(["alpha"])
  })
})

describe("errors", () => {
  it("maps a 400 to field errors, prefixed", () => {
    const e = new ApiError(400, { name: ["Required."] })
    expect(fieldErrorsOf(e)).toEqual({ name: "Required." })
    expect(fieldErrorsOf(e, "location_")).toEqual({
      location_name: "Required.",
    })
    expect(fieldErrorsOf(new ApiError(403, { detail: "no" }))).toBeNull()
  })
})

describe("progress", () => {
  it("counts the steps between Welcome and Done", () => {
    const s = STATE.steps
    expect(progressOf(s, 0)).toEqual({ at: 0, total: 5, pct: 0 })
    expect(progressOf(s, 2)).toEqual({ at: 2, total: 5, pct: 40 })
    expect(progressOf(s, 6)).toEqual({ at: 5, total: 5, pct: 100 })
    expect(progressOf(["welcome", "done"], 1).pct).toBe(100)
  })
  it("marks done, current and upcoming", () => {
    expect([0, 1, 2].map((i) => stepState(i, 1))).toEqual([
      "done",
      "current",
      "upcoming",
    ])
  })
})
