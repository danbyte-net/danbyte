import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

import { describe, expect, it } from "vitest"

import { cardAnchor } from "@/components/settings/settings-card"
import { INTEGRATION_CARDS } from "@/components/settings/integration-catalog"
import {
  SETTINGS_CARDS,
  SETTINGS_ELSEWHERE,
  SETTINGS_GROUPS,
  SETTINGS_PAGES,
  movedTo,
  opensAt,
  pageOf,
  scoreOf,
  searchSettings,
  settingsDoor,
  toSetting,
  visiblePages,
} from "./settings-catalog"
import type { HeldScopes } from "./settings-catalog"
import before from "./settings-before.fixture.json"
import { sourceCards, strayRoutes } from "./settings-sources"

const routes = import.meta.glob("../routes/*.tsx")

describe("settings catalog", () => {
  it("gives every page a group that exists", () => {
    const keys = new Set(SETTINGS_GROUPS.map((g) => g.key))
    for (const page of SETTINGS_PAGES) {
      if (page.group) expect(keys, `${page.key} group`).toContain(page.group)
    }
  })

  it("keys pages and cards uniquely", () => {
    const pageKeys = SETTINGS_PAGES.map((p) => p.key)
    expect(new Set(pageKeys).size).toBe(pageKeys.length)
    const cardKeys = SETTINGS_CARDS.map((c) => c.key)
    expect(new Set(cardKeys).size).toBe(cardKeys.length)
  })

  it("points every card at a page in the catalog", () => {
    const keys = new Set(SETTINGS_PAGES.map((p) => p.key))
    for (const card of SETTINGS_CARDS) {
      expect(keys, `${card.key} page`).toContain(card.page)
    }
  })

  it("keeps card anchors unique within a page", () => {
    const seen = new Map<string, string>()
    for (const card of SETTINGS_CARDS) {
      const id = `${card.page}#${cardAnchor(card.label)}`
      expect(seen.get(id), `${card.key} collides with ${seen.get(id)}`).toBe(
        undefined
      )
      seen.set(id, card.key)
    }
  })

  // Renaming a card in the JSX without the catalog leaves a result linking to
  // nothing; adding one without an entry leaves it unfindable.
  it("has an entry for every card on a settings page, and no other", () => {
    const inCatalog = SETTINGS_CARDS.filter((c) => !c.to).map(
      (c) => `${c.page}: ${c.label}`
    )
    const inSource = [
      ...sourceCards().map((c) => `${c.page}: ${c.title}`),
      // One card each, from a list.
      ...INTEGRATION_CARDS.map((c) => `integrations: ${c.label}`),
      "integrations: Plugins",
    ]
    expect(inSource.length).toBeGreaterThan(100)
    expect(inCatalog.sort()).toEqual([...new Set(inSource)].sort())
  })

  it("has each card under the tab the catalog says", () => {
    const wrong = sourceCards()
      .map((c) => ({
        ...c,
        says: SETTINGS_CARDS.find(
          (e) => e.page === c.page && e.label === c.title
        )?.tab,
      }))
      .filter((c) => c.says !== c.tab)
      .map((c) => `${c.page} › ${c.title}: ${c.says}, drawn in ${c.tab}`)
    expect(wrong).toEqual([])
  })

  it("finds every field by its label, on its own card", () => {
    // On so many cards that the word leads nowhere.
    const everywhere = new Set(
      (
        "Name,Kind,Enabled,Edit,Delete,Add,When,From,Default,Description," +
        "Provider,Port,Version scheme,Search,Reason,Mail,CPE,Package URL," +
        "File kind,Dashboard,Restart,Risk,Give this right,This deployment," +
        "Tables,Presets,Horizon,Wave,Crest,Address,Ask,Target,Hours,All devices,Site"
      ).split(",")
    )
    const lost: string[] = []
    for (const card of sourceCards()) {
      const entry = SETTINGS_CARDS.find(
        (c) => c.page === card.page && c.label === card.title
      )
      for (const field of card.fields)
        if (entry && !everywhere.has(field) && !scoreOf(entry, field))
          lost.push(`${card.page} › ${card.title}: "${field}"`)
    }
    expect(lost).toEqual([])
  })

  it("has a page for every settings address that is no redirect", () => {
    expect(strayRoutes()).toEqual([])
  })
})

const ALL: HeldScopes = {
  user: true,
  site: true,
  tenant: true,
  deployment: true,
  superuser: true,
}
const TENANT = { ...ALL, deployment: false, superuser: false }
const SITE = { ...TENANT, tenant: false }
const PERSON = { ...SITE, site: false }

const first = (q: string, held = ALL) => searchSettings(held, q).at(0)?.key
const keys = (q: string, held = ALL) =>
  searchSettings(held, q).map((h) => h.key)

describe("settings search", () => {
  it.each([
    ["logo", "general.identity"],
    ["proxy", "network.proxy"],
    ["syslog", "backups.change-log"],
    ["clock", "general.datetime"],
    ["certificate", "network.certificate"],
    ["change log", "backups.change-log"],
    ["where do I change the logo", "general.identity"],
    ["email not sent", "email.server"],
    ["approve", "changes.approval-rules"],
    ["reveal", "security.personal-logins"],
    ["datalix", "integrations.datalix"],
    ["vnet", "integrations.azure"],
    ["warranty", "lifecycle.coverage"],
    ["hide field", "devices.fields"],
    ["terminal closes", "security.terminal"],
    ["idle timeout", "security.sessions"],
    ["bind dn", "sign-in.ldap"],
    ["Default check interval", "monitoring.schedule"],
    ["email", "email"],
  ])("%s", (query, key) => {
    expect(keys(query).slice(0, 3)).toContain(key)
  })

  it("matches whole beginnings of words", () => {
    expect(first("logo")).toBe("general.identity")
    expect(keys("logo")).not.toContain("security.sessions")
    expect(keys("port")).not.toContain("general.report-cover")
    // The global search shows six.
    expect(keys("reveal", TENANT)).toContain("permissions")
  })

  it("offers nobody a card they can't open", () => {
    expect(keys("digest", TENANT)).toContain("email.digest")
    expect(keys("digest", SITE)).not.toContain("email.digest")
    expect(keys("last seen", { ...ALL, superuser: false })).not.toContain(
      "people.last-seen"
    )
    expect(keys("hide field", TENANT)).toContain("devices.fields")
    expect(keys("mail server", SITE)).toContain("email.server")
    expect(keys("clock", PERSON)).toEqual(["prefs.dates"])
    // Tags only for who may see them.
    expect(keys("tag")).not.toContain("tags")
    expect(
      searchSettings(PERSON, "tag", (t) => t === "tag").map((h) => h.key)
    ).toContain("tags")
  })

  it("offers a list only to an administrator who may view it", () => {
    const hits = (held: HeldScopes, type: string) =>
      searchSettings(held, "snmp community", (t) => t === type).map(
        (h) => h.key
      )
    expect(hits(TENANT, "snmpprofile")).toContain("devices.snmp-profiles")
    expect(hits(TENANT, "tag")).not.toContain("devices.snmp-profiles")
    expect(hits(PERSON, "snmpprofile")).not.toContain("devices.snmp-profiles")
  })

  it("links a card by its page and name", () => {
    expect(
      searchSettings(ALL, "drift").find((h) => h.key === "monitoring.drift")
        ?.target
    ).toEqual({ to: "/settings/monitoring", hash: "config-drift" })
    expect(toSetting("email.server", "tenant").search).toEqual({
      scope: "tenant",
    })
  })
})

// How things were called and where they were before 0.22 (and in its previews).
describe("what was there before", () => {
  it("is found by its old name", () => {
    const lost = Object.entries(before.words).filter(
      ([word, cards]) =>
        !cards.some((key) =>
          searchSettings(ALL, word, () => true).some((h) => h.key === key)
        )
    )
    expect(lost).toEqual([])
  })

  /** Follows an address the way the router does: the redirects of its route,
   * then the card link of the page (`use-card-link.ts`). */
  const follow = async (address: string): Promise<string> => {
    const [path, hash = ""] = address.split("#")
    const route = routes[`../routes/${path.slice(1).replaceAll("/", ".")}.tsx`]
    const { Route } = (await route()) as {
      Route: { options: { beforeLoad?: (at: unknown) => void } }
    }
    try {
      Route.options.beforeLoad?.({ location: { hash, search: {} } })
    } catch (e) {
      const { to, hash: at } = (e as { options: { to: string; hash?: string } })
        .options
      return at ? follow(`${to}#${at}`) : to
    }
    const moved = hash ? movedTo(path, hash) : undefined
    return moved
      ? follow(moved.hash ? `${moved.to}#${moved.hash}` : moved.to)
      : address
  }

  it("is reached at its old address", async () => {
    const wrong: string[] = []
    for (const [address, key] of Object.entries(before.addresses)) {
      const now = await follow(address)
      const card = SETTINGS_CARDS.find((c) => c.key === key)
      const left = SETTINGS_ELSEWHERE.find((e) => e.key === key)
      const right = card
        ? now === `${pageOf(card)?.to}#${cardAnchor(card.label)}`
        : left?.opens
          ? opensAt(now.split("#")[0], now.split("#").at(1) ?? "") ===
            left.opens
          : left?.to === now
      if (!right) wrong.push(`${address} → ${now} (${key})`)
    }
    expect(wrong).toEqual([])
  })

  it("is forwarded by the browser, which alone knows the #card", () => {
    const dir = join(process.cwd(), "src/routes")
    const wrong = readdirSync(dir).filter((f) => {
      const text = readFileSync(join(dir, f), "utf8")
      return text.includes("beforeLoad: forward(") && !/ssr: false/.test(text)
    })
    expect(wrong).toEqual([])
  })

  it("is for the same users as before", () => {
    const now = Object.fromEntries(
      SETTINGS_CARDS.map((c) => [
        c.key,
        [...c.scopes, ...(c.who ? [c.who] : [])],
      ])
    )
    // A tenant can now have a summary email of its own.
    const wider: Record<string, string[]> = {
      "email.digest": ["deployment", "tenant"],
    }
    for (const [key, rights] of Object.entries(before.rights))
      expect(now[key], key).toEqual(wider[key] ?? rights)
  })

  it("has a page at every old address", async () => {
    for (const path of before.pages)
      expect(await follow(path), path).toMatch(/^\/[a-z]/)
  })
})

describe("the way into Settings", () => {
  it("is a page the person may use", () => {
    const door = (held: HeldScopes) => {
      const page = settingsDoor(held)
      if (page.group) expect(visiblePages(held)).toContain(page)
      return page.key
    }
    expect(door(ALL)).toBe("general")
    expect(door(TENANT)).toBe("general")
    expect(door(SITE)).toBe("email")
    expect(door(PERSON)).toBe("preferences")
    expect(visiblePages(PERSON)).toHaveLength(0)
  })

  it("lets a tenant administrator to the table layouts, not the presets", () => {
    expect(visiblePages(TENANT).map((p) => p.key)).toContain("tables")
    expect(keys("layout presets", TENANT)).not.toContain("tables.presets")
  })
})

// Links in the app: by key (`toSetting`, checked when it runs), or to a page.
describe("links into Settings", () => {
  const files = readdirSync(join(process.cwd(), "src"), { recursive: true })
    .map(String)
    .filter((f) => /\.tsx?$/.test(f) && !/\.test\.|routeTree/.test(f))
    .map((f) => [f, readFileSync(join(process.cwd(), "src", f), "utf8")])

  it("resolves every card named by key", () => {
    const named = files.flatMap(([, s]) =>
      [...s.matchAll(/toSetting\(\s*"([^"]+)"/g)].map((m) => m[1])
    )
    expect(named.length).toBeGreaterThan(15)
    for (const key of named) expect(() => toSetting(key), key).not.toThrow()
  })

  it("names no card by its address", () => {
    // Two copies of an anchor drift apart.
    const byHand = files
      .filter(([, s]) =>
        /to="\/settings\/[^"]*"\s+(hash=|search=\{\{ scope)/.test(s)
      )
      .map(([f]) => f)
    expect(byHand).toEqual([])
  })

  it("goes to settings pages that exist", () => {
    const routes = readdirSync(join(process.cwd(), "src/routes"))
    const dead = files.flatMap(([f, s]) =>
      [...s.matchAll(/(?:to|href)[=:]\s*"(\/settings\/[a-z/-]+)"/g)]
        .map((m) => m[1])
        .filter((to) => {
          const name = to.slice(1).replaceAll("/", ".")
          return !routes.some((r) => r.replaceAll("_", "") === `${name}.tsx`)
        })
        .map((to) => `${f}: ${to}`)
    )
    expect(dead).toEqual([])
  })
})

describe("discovery settings search", () => {
  // They moved off the Discovery integration card into the monitoring
  // settings (#451); a search for any of them lands there.
  it("finds the host discovery section for its words", () => {
    for (const q of ["nmap", "WinRM", "deny subnets", "discovery"]) {
      expect(keys(q), q).toContain("monitoring.host-discovery")
    }
    const sweep = keys("ping sweep")
    expect(sweep).toContain("monitoring.address-discovery")
  })
})
