/**
 * What the settings pages hold, read from their source. Only the tests (and
 * whoever adds a card) use this: it is how `settings-catalog.test.ts` notices
 * a card or a field that the search does not know.
 */
import { existsSync, readFileSync, readdirSync } from "node:fs"
import { dirname, join, relative } from "node:path"
import ts from "typescript"

import { SETTINGS_PAGES } from "./settings-catalog"

const SRC = join(process.cwd(), "src")

/** A card is one of these elements with a `title`. */
const CARDS = new Set(["SettingsCard", "MonitoringCard", "LevelCard"])

/** Settings routes that are lists or steps of a page, not settings. */
const NOT_SETTINGS = /device-library_|vulnerabilities\.sync/

export interface SourceCard {
  page: string
  title: string
  /** The tab of the page it is drawn under. */
  tab?: string
  /** The labels a person can read on it, its dialogs included. */
  fields: string[]
  file: string
}

interface Unit {
  file: string
  node: ts.Node
}

const parsed = new Map<
  string,
  { units: Map<string, Unit>; imports: Map<string, string> }
>()

function resolve(from: string, spec: string): string | null {
  const base = spec.startsWith("@/")
    ? join(SRC, spec.slice(2))
    : spec.startsWith(".")
      ? join(dirname(from), spec)
      : null
  if (!base) return null
  return (
    [`${base}.tsx`, `${base}.ts`].find((candidate) => existsSync(candidate)) ??
    null
  )
}

/** A file's top-level functions and constants, and where its imports are. */
function parse(file: string) {
  const known = parsed.get(file)
  if (known) return known
  const source = ts.createSourceFile(
    file,
    readFileSync(file, "utf8"),
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX
  )
  const units = new Map<string, Unit>()
  const imports = new Map<string, string>()
  for (const st of source.statements) {
    if (ts.isFunctionDeclaration(st) && st.name)
      units.set(st.name.text, { file, node: st })
    else if (ts.isVariableStatement(st))
      for (const d of st.declarationList.declarations)
        if (ts.isIdentifier(d.name)) units.set(d.name.text, { file, node: d })
    if (ts.isImportDeclaration(st) && ts.isStringLiteral(st.moduleSpecifier)) {
      const target = resolve(file, st.moduleSpecifier.text)
      const named = st.importClause?.namedBindings
      if (target && named && ts.isNamedImports(named))
        for (const el of named.elements)
          imports.set(
            el.name.text,
            `${target}#${(el.propertyName ?? el.name).text}`
          )
    }
  }
  const out = { units, imports }
  parsed.set(file, out)
  return out
}

function unitOf(file: string, name: string): Unit | undefined {
  const { units, imports } = parse(file)
  const own = units.get(name)
  if (own) return own
  const [target, exported] = imports.get(name)?.split("#") ?? []
  // Shared building blocks hold no setting of their own.
  if (!target || /components\/(ui|forms)\//.test(target)) return undefined
  return parse(target).units.get(exported)
}

function text(node: ts.Node | undefined): string | undefined {
  if (!node) return undefined
  if (ts.isStringLiteralLike(node)) return node.text
  if (ts.isJsxExpression(node)) return text(node.expression)
  return undefined
}

const tagOf = (node: ts.Node): ts.JsxOpeningLikeElement | undefined =>
  ts.isJsxElement(node)
    ? node.openingElement
    : ts.isJsxSelfClosingElement(node)
      ? node
      : undefined

const attr = (tag: ts.JsxOpeningLikeElement, name: string) => {
  const found = tag.attributes.properties.find(
    (p) => ts.isJsxAttribute(p) && p.name.getText() === name
  )
  return found && ts.isJsxAttribute(found) ? text(found.initializer) : undefined
}

function walk(
  file: string,
  node: ts.Node,
  page: string,
  card: SourceCard | null,
  out: SourceCard[],
  seen: Set<string>,
  tab?: string
) {
  let here = card
  // `{ value: "ldap", label: "LDAP", cards: … }`
  if (ts.isObjectLiteralExpression(node)) {
    const has = (name: string) =>
      node.properties.find(
        (p): p is ts.PropertyAssignment =>
          ts.isPropertyAssignment(p) && p.name.getText() === name
      )
    if (has("cards")) tab = text(has("value")?.initializer) ?? tab
  }
  const tag = tagOf(node)
  if (tag) {
    const name = tag.tagName.getText()
    const title = CARDS.has(name) ? attr(tag, "title") : undefined
    if (title) {
      here = out.find((c) => c.title === title) ?? null
      if (!here) {
        here = { page, title, tab, fields: [], file: relative(SRC, file) }
        out.push(here)
      }
    }
    // SegmentedTabs and option lists are no fields.
    const label = attr(tag, "label")
    if (here && label && !here.fields.includes(label)) here.fields.push(label)
  }
  // `const FIELDS = [{ key, label }, …]`, mapped to controls. With a `value`
  // it is an option of a select, not a field.
  if (here && ts.isObjectLiteralExpression(node)) {
    const prop = (name: string) =>
      node.properties.find(
        (p): p is ts.PropertyAssignment =>
          ts.isPropertyAssignment(p) && p.name.getText() === name
      )
    // Nor is a filter of an object picker.
    const label =
      prop("key") && !prop("endpoint") && !prop("options")
        ? text(prop("label")?.initializer)
        : undefined
    if (label && !here.fields.includes(label)) here.fields.push(label)
  }
  if (
    ts.isIdentifier(node) &&
    /^[A-Z]/.test(node.text) &&
    !ts.isPropertyAccessExpression(node.parent)
  ) {
    const unit = unitOf(file, node.text)
    const key = `${tab ?? ""}|${here?.title ?? ""}|${unit?.file}|${node.text}`
    if (unit && unit.node !== node.parent && !seen.has(key)) {
      seen.add(key)
      walk(unit.file, unit.node, page, here, out, seen, tab)
    }
  }
  ts.forEachChild(node, (child) =>
    walk(file, child, page, here, out, seen, tab)
  )
}

/** Every card on the settings pages, as the source has them. */
export function sourceCards(): SourceCard[] {
  return SETTINGS_PAGES.flatMap((page) => {
    const file = join(
      SRC,
      "routes",
      `${page.to.slice(1).replace("/", ".")}.tsx`
    )
    const start = parse(file).units.get("Route")
    const out: SourceCard[] = []
    if (start) walk(file, start.node, page.key, null, out, new Set())
    return out
  })
}

/** Settings routes the catalog has no page for: redirects apart, none. */
export function strayRoutes(): string[] {
  const known = new Set(SETTINGS_PAGES.map((p) => p.to))
  return readdirSync(join(SRC, "routes"))
    .filter((f) => /^settings\..+\.tsx$/.test(f) && !NOT_SETTINGS.test(f))
    .filter((f) => {
      const to = `/settings/${f.slice(9, -4)}`
      if (f === "settings.index.tsx" || known.has(to)) return false
      return !/redirect\(|forward\(/.test(
        readFileSync(join(SRC, "routes", f), "utf8")
      )
    })
}
