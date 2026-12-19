import { useEffect, useState } from "react"
import { StreamLanguage, syntaxHighlighting } from "@codemirror/language"
import type { StreamParser } from "@codemirror/language"
import type { Extension } from "@codemirror/state"

import { isLazy, syntaxFor, syntaxStyle } from "./highlight"
import type { Highlight, LazyHighlight } from "./highlight"

// Languages from packages, each loaded on first use so a page that never
// shows SQL never downloads it. The viewer's own modes (highlight.ts) stay
// synchronous.

type Loader = () => Promise<Extension>

// legacy-modes types its parsers with @codemirror/streamparser, a copy of
// the same interface that TypeScript sees as a different class.
const legacy = (p: Promise<object>) =>
  p.then(
    (parser) =>
      StreamLanguage.define(parser as StreamParser<unknown>) as Extension
  )

const LOADERS: Record<LazyHighlight, Loader> = {
  html: () => import("@codemirror/lang-html").then((m) => m.html()),
  javascript: () =>
    import("@codemirror/lang-javascript").then((m) =>
      m.javascript({ jsx: true })
    ),
  typescript: () =>
    import("@codemirror/lang-javascript").then((m) =>
      m.javascript({ typescript: true, jsx: true })
    ),
  css: () => import("@codemirror/lang-css").then((m) => m.css()),
  sql: () => import("@codemirror/lang-sql").then((m) => m.sql()),
  markdown: () => import("@codemirror/lang-markdown").then((m) => m.markdown()),
  python: () => import("@codemirror/lang-python").then((m) => m.python()),
  shell: () =>
    legacy(import("@codemirror/legacy-modes/mode/shell").then((m) => m.shell)),
  powershell: () =>
    legacy(
      import("@codemirror/legacy-modes/mode/powershell").then(
        (m) => m.powerShell
      )
    ),
  toml: () =>
    legacy(import("@codemirror/legacy-modes/mode/toml").then((m) => m.toml)),
  nginx: () =>
    legacy(import("@codemirror/legacy-modes/mode/nginx").then((m) => m.nginx)),
  properties: () =>
    legacy(
      import("@codemirror/legacy-modes/mode/properties").then(
        (m) => m.properties
      )
    ),
  diff: () =>
    legacy(import("@codemirror/legacy-modes/mode/diff").then((m) => m.diff)),
  dockerfile: () =>
    legacy(
      import("@codemirror/legacy-modes/mode/dockerfile").then(
        (m) => m.dockerFile
      )
    ),
}

/** In the editor, JSON, YAML and XML use their full packages (folding,
 * indentation, bracket matching); the viewer keeps its lighter modes. */
const EDITOR_LOADERS: Partial<Record<Highlight, Loader>> = {
  json: () => import("@codemirror/lang-json").then((m) => m.json()),
  yaml: () => import("@codemirror/lang-yaml").then((m) => m.yaml()),
  xml: () => import("@codemirror/lang-xml").then((m) => m.xml()),
}

export type SyntaxUse = "view" | "edit"

const loaded = new Map<string, Extension>()
const pending = new Map<string, Promise<Extension>>()

function loaderFor(lang: Highlight, use: SyntaxUse): Loader | null {
  if (use === "edit" && EDITOR_LOADERS[lang]) return EDITOR_LOADERS[lang]
  return isLazy(lang) ? LOADERS[lang] : null
}

/** The colouring for `lang`, loading its package first when it has one. */
export function loadSyntax(
  lang: Highlight,
  use: SyntaxUse = "view"
): Promise<Extension> {
  const load = loaderFor(lang, use)
  if (!load) return Promise.resolve(syntaxFor(lang))
  const key = `${use}:${lang}`
  const done = loaded.get(key)
  if (done) return Promise.resolve(done)
  let p = pending.get(key)
  if (!p) {
    p = load()
      .then((ext) => {
        const full = [ext, syntaxHighlighting(syntaxStyle)]
        loaded.set(key, full)
        return full
      })
      .finally(() => pending.delete(key))
    pending.set(key, p)
  }
  return p
}

/** The colouring for `lang` as soon as it is there: a built-in mode at
 * once, a packaged one after its chunk loads (plain until then). */
export function useSyntax(lang: Highlight, use: SyntaxUse = "view"): Extension {
  const key = `${use}:${lang}`
  const now = loaderFor(lang, use) ? (loaded.get(key) ?? null) : syntaxFor(lang)
  const [late, setLate] = useState<{ key: string; ext: Extension } | null>(null)
  useEffect(() => {
    if (now) return
    let live = true
    loadSyntax(lang, use).then(
      (ext) => live && setLate({ key, ext }),
      () => {
        // A chunk that fails to load leaves the text plain.
      }
    )
    return () => {
      live = false
    }
  }, [now, lang, use, key])
  if (now) return now
  return late?.key === key ? late.ext : EMPTY
}

const EMPTY: Extension = []
