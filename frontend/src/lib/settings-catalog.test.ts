import { readFileSync } from "node:fs"
import { join } from "node:path"

import { describe, expect, it } from "vitest"

import { cardAnchor } from "@/components/settings/settings-card"
import {
  SETTINGS_CARDS,
  SETTINGS_GROUPS,
  SETTINGS_PAGES,
  matchCards,
} from "./settings-catalog"

// Where a page's cards are actually rendered. Most live in the route file;
// a few were lifted into components so a merged page's route stays thin.
const EXTRA_SOURCES: Record<string, string[]> = {
  monitoring: [
    "src/components/settings/monitoring-deployment.tsx",
    "src/components/monitoring/settings-form.tsx",
  ],
  separation: ["src/components/settings/separation-deployment.tsx"],
  security: ["src/components/settings/chat-model-card.tsx"],
  directory: ["src/components/settings/ldap-directory.tsx"],
  integrations: [
    "src/components/settings/plugins-section.tsx",
    "src/components/settings/integration-catalog.ts",
  ],
  updates: [
    "src/components/settings/services-section.tsx",
    "src/components/settings/whats-new-cards.tsx",
  ],
  preferences: [
    "src/components/settings/sidebar-card.tsx",
    "src/components/settings/whats-new-cards.tsx",
    "src/components/settings/picture-card.tsx",
    "src/components/settings/working-hours-card.tsx",
    "src/components/setup/guides-card.tsx",
    "src/components/password-section.tsx",
    "src/components/two-factor-section.tsx",
    "src/components/logins/my-logins-card.tsx",
    "src/components/api-tokens-section.tsx",
  ],
  "table-layouts": ["src/components/settings/layout-presets-card.tsx"],
  "tenant-policy": [
    "src/components/settings/report-cover-card.tsx",
    "src/components/vulnerabilities/policy-card.tsx",
  ],
  email: ["src/components/settings/address-card.tsx"],
  branding: ["src/components/settings/vulnerability-settings-card.tsx"],
}

function sourcesFor(pageKey: string): string {
  const page = SETTINGS_PAGES.find((p) => p.key === pageKey)
  if (!page) throw new Error(`no page ${pageKey}`)
  const route = page.to.replace(/^\/settings\/?/, "") || "index"
  const paths = [
    `src/routes/settings.${route}.tsx`,
    ...(EXTRA_SOURCES[pageKey] ?? []),
  ]
  return paths
    .map((p) => {
      try {
        return readFileSync(join(process.cwd(), p), "utf8")
      } catch {
        return ""
      }
    })
    .join("\n")
}

describe("settings catalog", () => {
  it("gives every page a group that exists", () => {
    const keys = new Set(SETTINGS_GROUPS.map((g) => g.key))
    for (const page of SETTINGS_PAGES) {
      expect(keys, `${page.key} group`).toContain(page.group)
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

  // The one that earns its keep: renaming a card in the JSX without updating
  // the catalog would leave a search result linking to an anchor that no
  // longer exists, and nothing else would notice.
  //
  // Three spellings, because three things render a card heading: `title` on a
  // SettingsCard, `label` on a page that maps its own list (Integrations draws
  // one section per vendor), and a bare `cardAnchor("…")` where a section is
  // not a SettingsCard but still has to own the anchor a result links to.
  it("still finds every card's title in the page that renders it", () => {
    const missing: string[] = []
    for (const card of SETTINGS_CARDS) {
      const source = sourcesFor(card.page)
      const spellings = [
        `title="${card.label}"`,
        `label: "${card.label}"`,
        `cardAnchor("${card.label}")`,
      ]
      if (!spellings.some((s) => source.includes(s))) {
        missing.push(`${card.key} → title="${card.label}"`)
      }
    }
    expect(missing).toEqual([])
  })
})

describe("discovery settings search", () => {
  // They moved off the Discovery integration card into the monitoring
  // settings (#451); a search for any of them lands there.
  it("finds the host discovery section for its words", () => {
    for (const q of ["nmap", "WinRM", "deny subnets", "discovery"]) {
      const keys = matchCards(SETTINGS_PAGES, q).map((m) => m.card.key)
      expect(keys, q).toContain("monitoring.host-discovery")
    }
    const sweep = matchCards(SETTINGS_PAGES, "ping sweep").map(
      (m) => m.card.key
    )
    expect(sweep).toContain("monitoring.address-discovery")
  })
})
