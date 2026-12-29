import { readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"

import ts from "typescript"
import { describe, expect, it } from "vitest"

import catalog from "./settings-catalog.json"

/**
 * Words that must not come back in what a person reads in the settings
 * (docs/design/visual-language.md, "Words"). Short on purpose: only words that
 * have no good use there, so a failure is always a real one.
 */
const NOT: [RegExp, string][] = [
  // "Deployment name" is a field of Azure's own.
  [/\bdeployments?\b(?! name\b)/i, "installation, or All tenants"],
  [/\boverrid(e|es|ing|den)\b/i, "own settings"],
  [/\binherit(s|ed|ing)?\b/i, "default"],
  [/\bblank\b/i, "empty"],
  [/\bIdPs?\b/, "identity provider"],
  [/\bcredentials?\b/i, "login"],
  [/\btimezones?\b/i, "time zone"],
  [/\bcolours?\b/i, "color"],
  [/\bair-?gapped\b/i, "without internet access"],
  [/\bSSRF\b/, "say what is blocked"],
  [/\brelay\b/i, "mail server"],
  [/\bpopovers?\b/i, "pop-up"],
  [/\bmini-tenant/i, "say what changes"],
  [/\bwhatever the\b/i, "say what it does"],
  [/\busers\.manage\b/, "administrator"],
  [/[a-z)] - [a-z]/, "a full stop"],
  [/[a-z]\.\.\.($|\s)/, "…"],
]

/** Files whose texts still have to be rewritten. */
const PENDING = new Set<string>()

/** Attributes, properties and calls whose text is shown. */
const SHOWN =
  /^(label|hint|info|title|description|detail|says|header|placeholder|emptyText|noneLabel|empty|searchPlaceholder|\w*Label|body|reason|warning|disabledNote|unit|aria-label)$/
const TOAST = /^(toast\.\w+|apiErrorToast|apiErrorDetail)$/

type Text = { line: number; text: string }

/** What a file shows: the text between tags, and strings in a shown place or
 * that read as a sentence. */
export function shownTexts(name: string, source: string): Text[] {
  const file = ts.createSourceFile(
    name,
    source,
    ts.ScriptTarget.Latest,
    true,
    name.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  )
  const found: Text[] = []
  const add = (node: ts.Node, raw: string) => {
    const text = raw.replace(/\s+/g, " ").trim()
    if (!/[A-Za-z]{2}/.test(text)) return
    const at = file.getLineAndCharacterOfPosition(node.getStart())
    found.push({ line: at.line + 1, text })
  }
  const owner = (node: ts.Node): ts.Node => {
    let at = node.parent
    while (
      ts.isConditionalExpression(at) ||
      ts.isJsxExpression(at) ||
      ts.isParenthesizedExpression(at) ||
      ts.isBinaryExpression(at)
    )
      at = at.parent
    return at
  }
  const visit = (node: ts.Node) => {
    if (ts.isImportDeclaration(node) || ts.isTypeNode(node)) return
    if (ts.isJsxText(node)) add(node, node.text)
    else if (ts.isStringLiteralLike(node) || ts.isTemplateExpression(node)) {
      const text = ts.isTemplateExpression(node)
        ? [node.head, ...node.templateSpans.map((s) => s.literal)]
            .map((part) => part.text)
            .join("…")
        : node.text
      const at = owner(node)
      const shown =
        (ts.isJsxAttribute(at) && SHOWN.test(at.name.getText())) ||
        (ts.isPropertyAssignment(at) &&
          at.name !== node &&
          SHOWN.test(at.name.getText())) ||
        (ts.isCallExpression(at) && TOAST.test(at.expression.getText()))
      if (shown || /^[A-Z][^/]* [a-z]/.test(text)) add(node, text)
    }
    ts.forEachChild(node, visit)
  }
  visit(file)
  return found
}

function complaints(texts: Text[], where: string, words = NOT): string[] {
  return texts.flatMap(({ line, text }) =>
    words
      .filter(([word]) => word.test(text))
      .map(([word, use]) => `${where}:${line} "${text}" ${word} → ${use}`)
  )
}

/** Words that must not come back anywhere in the app. */
const NOWHERE: [RegExp, string][] = [
  [/colour/i, "color"],
  [/utilis/i, "utilization"],
]

function everyFile(dir: string): string[] {
  return readdirSync(join(src, dir), { withFileTypes: true }).flatMap((e) => {
    const at = dir ? `${dir}/${e.name}` : e.name
    if (e.isDirectory()) return everyFile(at)
    return /\.tsx?$/.test(e.name) && !/\.test\.|routeTree/.test(e.name)
      ? [at]
      : []
  })
}

const src = join(process.cwd(), "src")
const listed = (dir: string, only = /./) =>
  readdirSync(join(src, dir))
    .filter((f) => /\.tsx?$/.test(f) && !f.includes(".test.") && only.test(f))
    .map((f) => `${dir}/${f}`)

const FILES = [
  ...listed("routes", /^settings\b/),
  ...listed("components/settings"),
  ...listed("components/logins"),
  "components/api-tokens-section.tsx",
  "components/discovery/host-discovery-settings.tsx",
  "components/monitoring/settings-cards.tsx",
  "components/open-terminals.tsx",
  "components/password-section.tsx",
  "components/two-factor-section.tsx",
  "components/write-mode.tsx",
]

describe("words in the settings", () => {
  it("finds the texts a file shows, and leaves its code alone", () => {
    const texts = shownTexts(
      "a.tsx",
      `const inherit = "deployment"
       const a = <Card title="Mail server" data-kind="relay" inherit={x}>
         Empty uses it.
         {on ? "Own settings" : "Default"}
       </Card>
       toast.success("Saved")
       const o = { label: "Default", kind: "override" }`
    ).map((t) => t.text)
    expect(texts).toEqual([
      "Mail server",
      "Empty uses it.",
      "Own settings",
      "Saved",
      "Default",
    ])
    expect(
      complaints(shownTexts("a.tsx", `<p>Blank uses the relay.</p>`), "a")
    ).toHaveLength(2)
  })

  it("uses the word list", () => {
    const bad = FILES.filter(
      (f) => !PENDING.has(f) && !PENDING.has("*")
    ).flatMap((f) =>
      complaints(shownTexts(f, readFileSync(join(src, f), "utf8")), f)
    )
    expect(bad).toEqual([])
  })

  it("uses the word list in the menu and the search", () => {
    const texts = [...catalog.groups, ...catalog.pages, ...catalog.cards].map(
      (e) => ({
        line: 0,
        text: `${e.label}. ${"description" in e ? e.description : ""}`,
      })
    )
    expect(PENDING.size ? [] : complaints(texts, "settings-catalog")).toEqual(
      []
    )
  })

  it("keeps to one word in the whole app", () => {
    const bad = everyFile("").flatMap((f) =>
      complaints(shownTexts(f, readFileSync(join(src, f), "utf8")), f, NOWHERE)
    )
    expect(bad).toEqual([])
  }, 60_000)
})
