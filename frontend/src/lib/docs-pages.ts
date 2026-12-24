/**
 * The docs' Markdown, for the tests that hold the app and the docs together:
 * which pages and anchors there are, and which settings the text names.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

import { SETTINGS_CARDS, SETTINGS_PAGES } from "./settings-catalog"
import type { SettingsCardEntry } from "./settings-catalog"

const DOCS = join(process.cwd(), "..", "docs")

export const DOCS_PAGES = readdirSync(DOCS, { recursive: true })
  .map(String)
  .filter((f) => f.endsWith(".md"))
  .map((f) => f.replaceAll("\\", "/"))
  .sort()

/** A page without its code blocks, line for line. */
export function proseOf(file: string): string[] {
  let fence = ""
  return readFileSync(join(DOCS, file), "utf8")
    .split("\n")
    .map((line) => {
      const mark = /^\s*(?:[-*]\s+)?(```+|~~~+)/.exec(line)?.[1]
      if (mark && !fence) {
        fence = mark
        return ""
      }
      if (fence) {
        if (mark?.startsWith(fence)) fence = ""
        return ""
      }
      return line
    })
}

/** The anchors of a page: of its headings, as the docs build makes them, and
 * those written out. */
export function anchorsOf(file: string): Set<string> {
  const found = new Set<string>()
  for (const line of proseOf(file)) {
    for (const m of line.matchAll(/\bid="([^"]+)"/g)) found.add(m[1])
    // `[](){#old-name}`, an anchor of its own.
    for (const m of line.matchAll(/\[\]\(\)\s*\{\s*#([\w-]+)/g)) found.add(m[1])
    // An anchor of a paragraph, a list or a table cell.
    const own = /^\{ #([\w-]+) \}$/.exec(line.trim())
    if (own) found.add(own[1])
    for (const m of line.matchAll(/\{: #([\w-]+) \}/g)) found.add(m[1])
    const heading = /^#{1,6}\s+(.*)$/.exec(line)?.[1]
    if (!heading) continue
    const given = /\{[^}]*#([\w-]+)[^}]*\}\s*$/.exec(heading)?.[1]
    if (given) {
      found.add(given)
      continue
    }
    const slug = heading
      .replace(/\s*\{[^}]*\}\s*$/, "")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .normalize("NFKD")
      .replace(/[^\w\s-]/g, "")
      .trim()
      .toLowerCase()
      .replace(/[-\s]+/g, "-")
    let free = slug
    for (let n = 1; found.has(free); n++) free = `${slug}_${n}`
    found.add(free)
  }
  return found
}

/** What is wrong with a link into the docs ("features/sso/#group-mapping");
 * null when its page and anchor exist. */
export function brokenDocsLink(link: string): string | null {
  const [path, anchor] = link.split("#")
  const page = path.replace(/^\/+|\/+$/g, "")
  const file = [`${page}.md`, page ? `${page}/index.md` : "index.md"].find(
    (f) => existsSync(join(DOCS, f))
  )
  if (!file) return `${link}: no such page`
  return anchor && !anchorsOf(file).has(anchor)
    ? `${link}: no such anchor`
    : null
}

/* ── the settings a text names ───────────────────────────────────────────── */

/** How the tabs of the pages are called (`<CardTabs>`). */
export const TAB_LABELS: Record<string, string> = {
  delivery: "Delivery",
  preview: "Preview",
  devices: "Devices",
  "floor-plans": "Floor plans",
  topology: "Topology",
  "site-map": "Site map",
  ldap: "LDAP",
  sso: "Single sign-on",
  checks: "Checks",
  alerts: "Alerts",
  discovery: "Discovery",
  snmp: "SNMP",
  integrations: "Integrations",
  assistant: "Assistant",
  plugins: "Plugins",
  backups: "Backups",
  retention: "Retention",
  display: "Display",
  profile: "Profile",
  menu: "Menu",
  "sign-in": "Sign-in & keys",
}

/** "Settings → Email → Delivery → Mail server", as the docs write it. */
export function pathOfCard(card: SettingsCardEntry): string {
  const page = SETTINGS_PAGES.find((p) => p.key === card.page)!
  return [
    ...(page.key === "preferences" ? [] : ["Settings"]),
    page.label,
    ...(card.tab ? [TAB_LABELS[card.tab]] : []),
    card.label,
  ].join(" → ")
}

const ends = (rest: string) => rest === "" || !/^[\w-]/.test(rest)

/** The label the text begins with, longest first. */
const take = (text: string, labels: readonly string[]) =>
  [...labels]
    .sort((a, b) => b.length - a.length)
    .find((l) => text.startsWith(l) && ends(text.slice(l.length)))

/**
 * Every "Settings → …" and "Preferences → …" that is no path on the screen:
 * page, then its tab if it has any, then the card; what follows a card is a
 * field of it.
 */
export function wrongSettingsPaths(file: string): string[] {
  const lines = proseOf(file)
  // Paths run over line ends; markup in between says nothing.
  const at: number[] = []
  let text = ""
  lines.forEach((line, n) => {
    const plain =
      line
        .replace(/^\s*(>|[-*]|\d+\.)?\s*/, "")
        .replace(/\]\([^)]*\)/g, "")
        .replace(/[*`[]/g, "")
        .replaceAll("›", "→") + (line.trim() ? " " : "\n\n")
    at.push(...Array<number>(plain.length).fill(n))
    text += plain
  })
  const wrong: string[] = []
  // "Account Settings → …" is PRTG's; "Monitoring → Settings" a menu entry.
  const start = /(?<!→ ?|Account )\b(Settings|Preferences) → */g
  for (const m of text.matchAll(start)) {
    let rest = text.slice(m.index + m[0].length)
    const say = (why: string) =>
      wrong.push(
        `${file}:${at[m.index] + 1} ${text.slice(m.index, m.index + 90).trim()}: ${why}`
      )
    const step = (labels: readonly string[]) => {
      const label = take(rest, labels)
      if (label === undefined) return undefined
      const after = rest.slice(label.length)
      const arrow = /^ → */.exec(after)
      rest = arrow ? after.slice(arrow[0].length) : ""
      return label
    }
    let page = SETTINGS_PAGES.find((p) => p.key === "preferences")!
    if (m[1] === "Settings") {
      const label = step(
        SETTINGS_PAGES.filter((p) => p.key !== "preferences").map(
          (p) => p.label
        )
      )
      if (!label) {
        say("no such page")
        continue
      }
      page = SETTINGS_PAGES.find((p) => p.label === label)!
    }
    if (!rest) continue
    const cards = SETTINGS_CARDS.filter((c) => c.page === page.key)
    const tabs = [...new Set(cards.flatMap((c) => c.tab ?? []))]
    let mine = cards
    if (tabs.length) {
      const label = step(tabs.map((t) => TAB_LABELS[t]))
      if (!label) {
        say(`${page.label} has no such tab`)
        continue
      }
      if (!rest) continue
      mine = cards.filter((c) => c.tab && TAB_LABELS[c.tab] === label)
    }
    if (!step(mine.map((c) => c.label))) say("no such card there")
  }
  return wrong
}
