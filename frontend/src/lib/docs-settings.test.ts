import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

import { describe, expect, it } from "vitest"

import { DOCS_LINKS } from "./docs-links"
import {
  DOCS_PAGES,
  TAB_LABELS,
  brokenDocsLink,
  pathOfCard,
  proseOf,
  wrongSettingsPaths,
} from "./docs-pages"
import { SETTINGS_CARDS, SETTINGS_PAGES } from "./settings-catalog"
import type { SettingsCardEntry } from "./settings-catalog"
import { sourceCards } from "./settings-sources"

/** Names old places on purpose, to say how not to write. */
const NOT_ABOUT = new Set(["design/visual-language.md"])
const LIST = "reference/app-settings.md"

/** In a dialog of a card, and no setting. */
const NO_SETTING = new Set([
  "changes.approval-rules: Give this right",
  "changes.approval-rules: Add",
  "lifecycle.vulnerabilities: Search",
  "lifecycle.vulnerabilities: CPE",
  "lifecycle.vulnerabilities: Package URL",
  "lifecycle.vulnerabilities: Version scheme",
  "prefs.sidebar: Dashboard",
  "security.terminal: Reason",
])

const files = (dir: string, wanted: RegExp) =>
  readdirSync(dir, { recursive: true })
    .map(String)
    .filter((f) => wanted.test(f) && !/test|routeTree|node_modules/.test(f))
    .map((f) => [f, readFileSync(join(dir, f), "utf8")])

describe("settings in the docs", () => {
  it("are named by the page, tab and card they are on", () => {
    const wrong = DOCS_PAGES.filter((f) => !NOT_ABOUT.has(f)).flatMap(
      wrongSettingsPaths
    )
    expect(wrong).toEqual([])
  })

  it("are at addresses that exist", () => {
    const known = new Set([
      ...SETTINGS_PAGES.map((p) => p.to),
      ...SETTINGS_CARDS.flatMap((c) => c.to ?? []),
    ])
    const wrong = DOCS_PAGES.filter((f) => !NOT_ABOUT.has(f)).flatMap((f) =>
      [
        ...proseOf(f)
          .join("\n")
          .matchAll(/`(\/settings\/[a-z/-]+)/g),
      ]
        .filter((m) => !known.has(m[1]))
        .map((m) => `${f}: ${m[1]}`)
    )
    expect(wrong).toEqual([])
  })

  it("calls the tabs as the pages do", () => {
    const routes = files(join(process.cwd(), "src/routes"), /\.tsx$/)
    const labels = Object.fromEntries(
      routes
        .filter(([f]) => /^(settings\.|preferences)/.test(f))
        .flatMap(([, text]) => [
          ...text.matchAll(
            /value: "([a-z-]+)",\s+label: "([^"]+)",(?:\s*\/\/.*)*\s+cards:/g
          ),
        ])
        .map((m) => [m[1], m[2]])
    )
    expect(labels).toEqual(TAB_LABELS)
  })
})

describe("the list of all settings", () => {
  const text = proseOf(LIST).join("\n")
  const sectionOf = (card: SettingsCardEntry) => {
    const at = text.indexOf(`{#${card.key.replace(".", "-")}}`)
    const rest = text.slice(at)
    const end = rest.slice(1).search(/\n#{2,3} /)
    return at < 0 ? "" : end < 0 ? rest : rest.slice(0, end + 1)
  }
  /** Its level and who may change it, by the catalog. */
  const levelOf = (card: SettingsCardEntry) => {
    const name: Record<string, string> = {
      deployment: "all tenants",
      tenant: "tenant",
      site: "site",
      user: "you",
    }
    return (card.level ? [card.level] : card.scopes)
      .map((s) => name[s])
      .join(", ")
  }

  it("has the pages in the order of the menu", () => {
    const pages = [...text.matchAll(/^## .*\{#([\w-]+)\}$/gm)].map((m) => m[1])
    expect(pages).toEqual(SETTINGS_PAGES.map((p) => p.key))
  })

  it.each(SETTINGS_CARDS.map((c) => [c.key, c] as const))(
    "says where %s is, its level and its docs",
    (_, card) => {
      const section = sectionOf(card)
      expect(section).toContain(`**${pathOfCard(card)}**`)
      expect(section).toContain(`Level: ${levelOf(card)}. Who: `)
      expect(/Who: superusers/.test(section)).toBe(card.who === "superuser")
      if (card.docs) {
        const [page, anchor] = card.docs.replace("/#", "#").split("#")
        const file = page.replace(/\/$/, "").split("/").at(-1)
        expect(section).toContain(`${file}.md${anchor ? `#${anchor}` : ""})`)
      }
    }
  )

  it("has every field of every card", () => {
    const missing: string[] = []
    for (const found of sourceCards()) {
      const card = SETTINGS_CARDS.find(
        (c) => c.page === found.page && c.label === found.title
      )
      if (!card) continue
      const section = sectionOf(card).toLowerCase()
      for (const field of found.fields)
        if (!section.includes(field.toLowerCase()))
          missing.push(`${card.key}: ${field}`)
    }
    expect(missing.filter((m) => !NO_SETTING.has(m))).toEqual([])
  })
})

describe("links from the app into the docs", () => {
  it("go to a page and anchor that exist, from the routes", () => {
    const wrong = Object.values(DOCS_LINKS).flatMap(
      (link) => brokenDocsLink(link) ?? []
    )
    expect(wrong).toEqual([])
  })

  it("go to a page and anchor that exist, from the settings", () => {
    const wrong = SETTINGS_CARDS.flatMap((c) =>
      c.docs ? (brokenDocsLink(c.docs) ?? []) : []
    )
    expect(wrong).toEqual([])
  })

  it("go to a page and anchor that exist, from anywhere else", () => {
    // Every text that looks like one: in `docsUrl(…)`, and in the setup list
    // and the upgrade notes, which the server sends.
    const link =
      /"((?:access|architecture|automation|connectivity|dcim|features|getting-started|ipam|monitoring|organization|reference)\/[a-z0-9-]+\/?(?:#[a-z0-9_-]+)?)"/g
    const app = files(join(process.cwd(), "src"), /\.tsx?$/).filter(
      ([, text]) => /docsUrl\(|docs:/.test(text)
    )
    const server = files(join(process.cwd(), "..", "core"), /\.py$/).filter(
      ([, text]) => /docs=|"features\//.test(text)
    )
    const links = [...app, ...server].flatMap(([f, text]) =>
      [...text.matchAll(link)].map((m) => [f, m[1]])
    )
    expect(links.length).toBeGreaterThan(40)
    const wrong = links.flatMap(([f, to]) => {
      const why = brokenDocsLink(to)
      return why ? [`${f}: ${why}`] : []
    })
    expect(wrong).toEqual([])
  })
})
