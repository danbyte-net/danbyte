import { readFileSync, readdirSync } from "node:fs"
import { join, relative } from "node:path"
import ts from "typescript"
import { describe, expect, it } from "vitest"

import { refusedWrite } from "@/lib/change-set"
import type { WriteRules } from "@/lib/change-set"

// Every write a change set refuses has to be said by the control that makes it
// (`writes="POST /api/…"`, components/change-sets/write-gate.tsx), so nobody
// fills in a dialog to hear it from Save. This reads the app's source for its
// requests and asks the server's own rules about each. They are kept in
// change-set-writes.fixture.json by planning/tests_change_set_writes.py.

const SRC = join(__dirname, "..")
const { types, refused, writes } = JSON.parse(
  readFileSync(join(__dirname, "change-set-writes.fixture.json"), "utf8")
) as {
  types: string[]
  refused: Record<string, string>
  writes: WriteRules
}
const rules = { ...writes, free: writes.free.map((f) => new RegExp(f)) }
const why = (write: string) =>
  refusedWrite(write, new Set(types), refused, rules)

/** Refused, and turned off by something above the control. */
const ABOVE: [RegExp, string][] = [
  [/\/api\/floor-plan/, "In a change set a floor plan opens only to look at"],
  [
    /POST \/api\/(monitoring\/(alert-rules|silences|channels)|blueprints|deploy-pipelines)\//,
    "A form page: its links and its Save go by the page",
  ],
  [
    /\/api\/(discovery\/deployment|monitoring\/settings|eol\/settings|vulnerabilities\/policy|agent\/settings|assistant\/connection|deployment\/(component-popover|device-fields|prove)|integrations\/settings|sites\/\{\}\/settings|plugins\/\{\}|system\/upgrade\/upload|model-packs\/library\/install|tenant-settings|deployment\/email|scripts\/\{\})/,
    "A settings card, off with its page",
  ],
  [/\/api\/(setup|rbac\/site-access)\//, "The setup wizard, off with its page"],
  [/DELETE \/api\/deliveries\/\{\}\//, "The page's own Delete"],
  [
    /POST \/api\/(io\/\{\}\/import|sbom|background-runs\/\{\}\/\{\})\//,
    "Imports, behind OutsideSet",
  ],
  [
    /POST \/api\/(ips|prefixes|sites|vlans)\/bulk-update\//,
    "A bulk edit page: its links and its Save go by the page",
  ],
  [
    /POST \/api\/(cabinets\/\{\}\/arrange|device-profile-assignments\/(\{\}\/reapply|set)|application-group-assignments\/set|monitoring\/sla-(check-groups|members\/bulk-add)|automation-targets\/\{\}\/test|planning\/planned-changes\/\{\}\/(accept|apply|cancel)|model-packs)\//,
    "Said by the button that leads there, in another file",
  ],
  [
    /POST \/api\/(cabinets\/\{\}\/sync-from-type|interfaces\/reset)\//,
    "Behind OutsideSet",
  ],
  [
    /POST \/api\/planning\/planned-changes\/$/,
    "Planning on a task: not offered while working in a set",
  ],
  [
    /(PUT \/api\/eol\/platforms|DELETE \/api\/(prtg\/sensor-pins|windows-connections)|PATCH \/api\/prtg\/connections|POST \/api\/monitoring\/policies|POST \/api\/catalyst-changes\/accept-selected|POST \/api\/monitoring\/assignments|PATCH \/api\/monitoring\/(assignments|policies|sla-check-groups)|POST \/api\/device-types\/import-yaml|POST \/api\/virtualization-sources\/\{\}\/sync|POST \/api\/discovery\/findings\/take-back|POST \/api\/oncall\/people)/,
    "The same button says another write of it, or the one that opens it does",
  ],
]
const isAbove = (write: string) => ABOVE.some(([w]) => w.test(write))

function sources(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const at = join(dir, e.name)
    if (e.isDirectory()) return sources(at)
    return /\.tsx?$/.test(e.name) && !/\.test\.|routeTree/.test(e.name)
      ? [at]
      : []
  })
}

/** `/api/racks/${id}/` as "/api/racks/{}/"; null when it is not to be read. */
function pathOf(
  node: ts.Expression,
  consts: Map<string, ts.Expression>
): string | null {
  if (ts.isStringLiteralLike(node)) return node.text
  if (ts.isIdentifier(node)) {
    const value = consts.get(node.text)
    return value && !ts.isIdentifier(value) ? pathOf(value, consts) : null
  }
  if (ts.isCallExpression(node) && node.arguments.length)
    return pathOf(node.arguments[0], consts) // allSites("/api/…")
  if (!ts.isTemplateExpression(node)) return null
  return node.templateSpans.reduce((text, span) => {
    const inner = ts.isIdentifier(span.expression)
      ? pathOf(span.expression, consts)
      : null
    return text + (inner?.startsWith("/api") ? inner : "{}") + span.literal.text
  }, node.head.text)
}

function methods(init: ts.Expression | undefined): string[] {
  if (!init || !ts.isObjectLiteralExpression(init)) return []
  const method = init.properties.find(
    (p): p is ts.PropertyAssignment =>
      ts.isPropertyAssignment(p) && p.name.getText() === "method"
  )?.initializer
  if (!method) return []
  const said = ts.isConditionalExpression(method)
    ? [method.whenTrue, method.whenFalse]
    : [method]
  return said.filter(ts.isStringLiteralLike).map((m) => m.text)
}

/** The list a write is about: one form creates and edits, so it says one. */
const listOf = (write: string) =>
  write.split(" ")[1].replace(/(\/\{\})+\/$/, "/")

/** What the app asks for and what its controls say, by file. */
function scan() {
  const made = new Map<string, string[]>()
  const said = new Set<string>()
  const forms = new Set<string>()
  for (const file of sources(SRC)) {
    const source = ts.createSourceFile(
      file,
      readFileSync(file, "utf8"),
      ts.ScriptTarget.Latest,
      true
    )
    const consts = new Map<string, ts.Expression>()
    const calls: ts.CallExpression[] = []
    const visit = (node: ts.Node) => {
      if (
        ts.isVariableDeclaration(node) &&
        ts.isIdentifier(node.name) &&
        node.initializer
      )
        consts.set(node.name.text, node.initializer)
      if (ts.isCallExpression(node)) calls.push(node)
      if (
        ts.isStringLiteralLike(node) &&
        /^(POST|PUT|PATCH|DELETE) \/api\//.test(node.text)
      ) {
        said.add(node.text)
        forms.add(`${relative(SRC, file)} ${listOf(node.text)}`)
      }
      ts.forEachChild(node, visit)
    }
    visit(source)
    for (const call of calls)
      for (const method of /^bulkWrite\b/.test(call.expression.getText())
        ? ["POST"]
        : methods(call.arguments[1])) {
        const path = pathOf(call.arguments[0], consts)
        if (!path?.startsWith("/api/") || path.startsWith("/api/{}")) continue
        const clean = path.split("?")[0].replace(/\/\{\}$/, "/")
        const write = `${method} ${clean}`
        made.set(write, [...(made.get(write) ?? []), relative(SRC, file)])
      }
  }
  return { made, said, forms }
}

describe("writes a change set refuses", () => {
  const { made, said, forms } = scan()

  it("finds the app's requests", () => {
    expect(made.size).toBeGreaterThan(300)
  })

  it("are each said by the control that makes them", () => {
    const unsaid = [...made]
      .filter(([w]) => why(w) && !said.has(w) && !isAbove(w))
      .filter(
        ([w, files]) =>
          w.startsWith("DELETE") ||
          !files.every((f) => forms.has(`${f} ${listOf(w)}`))
      )
      .map(([w, files]) => `${w}  ${[...new Set(files)].join(", ")}`)
      .sort()
    expect(unsaid).toEqual([])
  })

  it("are each said where they are made", () => {
    // Said elsewhere is not enough: another button of the same request.
    const unsaid = [...made]
      .filter(([w]) => why(w) && !isAbove(w))
      .flatMap(([w, files]) =>
        [...new Set(files)]
          .filter((f) => f.endsWith(".tsx") && !forms.has(`${f} ${listOf(w)}`))
          .map((f) => `${w}  ${f}`)
      )
      .sort()
    expect(unsaid).toEqual([])
  })

  it("are written the way the app asks for them", () => {
    const wrong = [...said].filter((w) => !made.has(w) && !why(w))
    expect(wrong).toEqual([])
  })

  it("lets a rule be tried, which saves nothing", () => {
    expect(made.has("POST /api/compliance-rules/try-config/")).toBe(true)
    expect(why("POST /api/compliance-rules/try-config/")).toBeFalsy()
  })

  it("has no reason left over", () => {
    const unused = ABOVE.filter(
      ([w]) => ![...made.keys()].some((m) => w.test(m) && why(m))
    )
    expect(unused).toEqual([])
  })
})
