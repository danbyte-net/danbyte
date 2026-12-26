import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useNavigate } from "@tanstack/react-router"
import { Upload } from "lucide-react"
import { toast } from "sonner"

import { api, ApiError, apiErrorMessage } from "@/lib/api"
import type { Blueprint } from "@/lib/api"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Field, FormText } from "@/components/forms"
import { ScopeField, useScopeState } from "@/components/local-catalog"
import { putDraft } from "@/components/blueprints/draft"

// Import a blueprint from a .yaml file (docs/features/blueprints.md). The
// server reads the header and checks the body like Add blueprint; a body
// that doesn't pass can be opened in the editor to fix.

const MAX_FILE = 68 * 1024

/** The header's name and description, as the export writes them. */
export function readHeader(text: string): {
  name: string
  description: string
} {
  const lines = text.replace(/^\ufeff/, "").split(/\r?\n/)
  const out = { name: "", description: "" }
  if (lines[0]?.trim() !== "# Danbyte blueprint") return out
  let last = ""
  for (const line of lines.slice(1)) {
    if (!line.startsWith("#")) break
    const m = /^#\s?(name|description|version):\s?(.*)$/.exec(line)
    const more = /^#\s{3}(.*)$/.exec(line)
    if (m) {
      last = m[1]
      if (last !== "version") out[last as "name" | "description"] = m[2].trim()
    } else if (more && last === "description")
      out.description += `\n${more[1].trim()}`
  }
  return out
}

function bodyOf(text: string): string {
  const lines = text.replace(/^\ufeff/, "").split(/\r?\n/)
  if (lines[0]?.trim() !== "# Danbyte blueprint") return text
  let i = 1
  while (i < lines.length && lines[i].startsWith("#")) i++
  while (i < lines.length && !lines[i].trim()) i++
  return lines.slice(i).join("\n")
}

export function ImportBlueprintButton() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button
        writes="POST /api/blueprints/import/"
        size="sm"
        variant="outline"
        onClick={() => setOpen(true)}
      >
        <Upload className="h-3.5 w-3.5" /> Import
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && <ImportBody onClose={() => setOpen(false)} />}
      </Dialog>
    </>
  )
}

function ImportBody({ onClose }: { onClose: () => void }) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const [text, setText] = useState<string | null>(null)
  const [fileName, setFileName] = useState("")
  const [name, setName] = useState("")
  const [problems, setProblems] = useState<string[]>([])
  const [nameError, setNameError] = useState<string | undefined>()
  const [siteError, setSiteError] = useState<string | undefined>()
  const scope = useScopeState(false)

  const run = useMutation({
    mutationFn: () =>
      api<Blueprint>("/api/blueprints/import/", {
        method: "POST",
        body: JSON.stringify({ text, name, ...scope.payload }),
      }),
    onSuccess: (b) => {
      void qc.invalidateQueries({ queryKey: ["blueprints"] })
      toast.success(`Imported ${b.name}`)
      onClose()
      void nav({ to: "/blueprints/$id", params: { id: b.id } })
    },
    onError: (err) => {
      const body =
        err instanceof ApiError && err.body && typeof err.body === "object"
          ? (err.body as Record<string, unknown>)
          : {}
      const list = (v: unknown) =>
        Array.isArray(v) ? v.map(String) : v ? [String(v)] : []
      setNameError(list(body.name).concat(list(body.slug))[0])
      setSiteError(list(body.owning_site_id)[0])
      const rest = [...list(body.body), ...list(body.text)]
      setProblems(
        rest.length || body.name || body.slug || body.owning_site_id
          ? rest
          : [apiErrorMessage(err)]
      )
    },
  })

  const onFile = async (f: File | undefined) => {
    setProblems([])
    setNameError(undefined)
    if (!f) return
    if (f.size > MAX_FILE) {
      setText(null)
      setProblems(["The file is larger than 68 KB."])
      return
    }
    const t = await f.text()
    setText(t)
    setFileName(f.name)
    const head = readHeader(t)
    setName(head.name || f.name.replace(/\.ya?ml$/i, ""))
  }

  const bodyProblems = problems.length > 0 && !nameError
  return (
    <DialogContent size="lg">
      <DialogHeader>
        <DialogTitle>Import blueprint</DialogTitle>
        <DialogDescription>
          A .yaml file exported from Danbyte, or a blueprint body.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-3">
        <Field label="File">
          <input
            type="file"
            accept=".yaml,.yml"
            onChange={(e) => void onFile(e.target.files?.[0])}
            className="text-[12px] file:mr-2 file:rounded-md file:border file:border-border file:bg-transparent file:px-2 file:py-1 file:text-[12px] file:text-foreground"
          />
        </Field>
        {text !== null && (
          <FormText
            label="Name"
            required
            value={name}
            onChange={(v) => {
              setName(v)
              setNameError(undefined)
            }}
            error={nameError}
          />
        )}
        {text !== null && scope.show && (
          <ScopeField
            value={scope.scope}
            onChange={(v) => {
              scope.setScope(v)
              setSiteError(undefined)
            }}
            error={siteError}
          />
        )}
        {problems.length > 0 && (
          <ul className="grid gap-0.5 text-[12px] text-destructive">
            {problems.slice(0, 8).map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ul>
        )}
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>
          Cancel
        </Button>
        {bodyProblems && text !== null && (
          <Button
            variant="outline"
            onClick={() => {
              putDraft({
                name: name || fileName,
                description: readHeader(text).description,
                body: bodyOf(text),
              })
              onClose()
              void nav({ to: "/blueprints/new", search: { draft: 1 } })
            }}
          >
            Fix in editor
          </Button>
        )}
        <Button
          writes="POST /api/blueprints/import/"
          disabled={text === null || !name.trim() || run.isPending}
          onClick={() => run.mutate()}
        >
          {run.isPending ? "Importing…" : "Import"}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}
