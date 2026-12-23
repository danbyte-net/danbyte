import { useState } from "react"

import { FormText } from "@/components/forms"
import {
  LevelCard,
  useTenantOnly,
  useTenantSettings,
} from "@/components/settings/levels"

interface FileTypes extends Record<string, unknown> {
  document_extra_extensions: string[]
}

/** "DWG, .bin" → ["bin", "dwg"], the shape the server stores. */
function parseExtensions(text: string): string[] {
  const out = text
    .split(",")
    .map((e) => e.trim().replace(/^\./, "").toLowerCase())
    .filter(Boolean)
  return [...new Set(out)].sort()
}

/** File types a document may have besides the built-in ones (#545). */
export function FileTypesCard() {
  const stores = useTenantOnly<FileTypes>(["document_extra_extensions"])
  const builtin = useTenantSettings().data?.document_builtin_extensions ?? []
  return (
    <LevelCard<FileTypes>
      title="Document file types"
      description="Which other file types users can upload as documents."
      stores={stores}
    >
      {(f) => (
        <Extensions
          value={f.value.document_extra_extensions}
          onChange={(v) => f.set("document_extra_extensions", v)}
          builtin={builtin}
          error={f.errors.document_extra_extensions}
        />
      )}
    </LevelCard>
  )
}

function Extensions({
  value,
  onChange,
  builtin,
  error,
}: {
  value: string[]
  onChange: (v: string[]) => void
  builtin: string[]
  error?: string
}) {
  // As typed: a list made again from the parsed value would eat the comma.
  const [text, setText] = useState<string | null>(null)
  const shown =
    text !== null && parseExtensions(text).join() === value.join()
      ? text
      : value.join(", ")
  return (
    <FormText
      label="Extra file types"
      info={`Separate with commas. Always allowed: ${builtin.join(", ")}. Never allowed: programs, scripts, HTML and SVG.`}
      placeholder="dwg, bin"
      mono
      value={shown}
      onChange={(v) => {
        setText(v)
        onChange(parseExtensions(v))
      }}
      error={error}
    />
  )
}
