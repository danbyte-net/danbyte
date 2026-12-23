import { readFileSync, readdirSync } from "node:fs"
import { join, relative } from "node:path"

import ts from "typescript"
import { expect, it } from "vitest"

const SRC = join(__dirname, "..")

/** Texts between tags that begin like a code comment: `//` inside JSX is not
 * a comment, it is shown on the page. */
function commentsShown(file: string): string[] {
  const text = readFileSync(file, "utf8")
  if (!text.includes("//") && !text.includes("/*")) return []
  const source = ts.createSourceFile(
    file,
    text,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX
  )
  const out: string[] = []
  const visit = (node: ts.Node) => {
    if (ts.isJsxText(node) && /(^|\s)(\/\/|\/\*)\s/.test(node.text)) {
      const { line } = source.getLineAndCharacterOfPosition(node.getStart())
      out.push(`${relative(SRC, file)}:${line + 1}`)
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return out
}

it("no code comment is shown on a page", () => {
  const files = readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .filter((f) => f.endsWith(".tsx"))
    .map((f) => join(SRC, f))
  expect(files.length).toBeGreaterThan(300)
  expect(files.flatMap(commentsShown)).toEqual([])
}, 60_000)
