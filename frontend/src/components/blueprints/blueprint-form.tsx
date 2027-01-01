import { useCallback, useEffect, useRef, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { patchVersioned, useOpened } from "@/lib/edit-conflict"
import type {
  Blueprint,
  BlueprintCheck,
  BlueprintDocument,
  BlueprintDump,
  BlueprintKinds,
  BlueprintWritePayload,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useMe } from "@/lib/use-me"
import {
  Field,
  FormFooter,
  FormSection,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { ScopeField, useScopeState } from "@/components/local-catalog"
import { Button } from "@/components/ui/button"
import { CodeEditor } from "@/components/code-editor"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { BlueprintBuilder, ErrorLines } from "@/components/blueprints/builder"
import type { BlueprintDraft } from "@/components/blueprints/draft"

// Add / edit a blueprint: its name and the YAML body. The body is checked as
// you type; saving runs the same check (docs/features/blueprints.md).

/** What a new blueprint starts with: one of each common piece, so the
 * shape is on screen instead of in the docs. */
export const STARTER_BODY = `parameters:
  mgmt:
    type: prefix
    label: Management prefix
    default: 10.0.0.0/24

objects:
  - rack: {ref: r1, name: "{{ site.short_name }}-R1", u_height: 42}
  - prefix: {ref: mgmt, prefix: "{{ mgmt }}", description: Management}
`

const CHECK_URL = "/api/blueprints/check/"

function slugify(s: string): string {
  return s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 128)
}

type Mode = "builder" | "yaml"
const MODE_KEY = "danbyte.blueprintEditor"

function storedMode(): Mode {
  try {
    return localStorage.getItem(MODE_KEY) === "yaml" ? "yaml" : "builder"
  } catch {
    return "builder"
  }
}

export interface BlueprintFormProps {
  blueprint?: Blueprint
  /** A body to review before it is created: Save as blueprint, import. */
  draft?: BlueprintDraft | null
  onSaved: (b: Blueprint) => void
  onCancel: () => void
}

export function BlueprintForm({
  blueprint,
  draft,
  onSaved,
  onCancel,
}: BlueprintFormProps) {
  const isEdit = !!blueprint
  const opened = useOpened(blueprint)
  const qc = useQueryClient()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const [name, setName] = useState(blueprint?.name ?? draft?.name ?? "")
  const [slug, setSlug] = useState(
    blueprint?.slug ?? (draft ? slugify(draft.name) : "")
  )
  const [slugDirty, setSlugDirty] = useState(isEdit)
  const [description, setDescription] = useState(
    blueprint?.description ?? draft?.description ?? ""
  )
  const [body, setBody] = useState(
    blueprint?.body ?? draft?.body ?? STARTER_BODY
  )
  const [note, setNote] = useState("")
  // New blueprints and drafts pick a scope; an existing one shows its own,
  // changed through Promote to global on its page.
  const scope = useScopeState(isEdit)
  const { siteSeparation } = useMe()
  const contents = useBodySummary(body)
  const editor = useEditorMode(body, setBody)

  const save = useMutation({
    mutationFn: async () => {
      // The builder's last change is written to YAML before saving.
      const current = await editor.flush()
      const payload: BlueprintWritePayload = {
        name,
        slug: slug || undefined,
        description,
        body: current ?? body,
        ...scope.payload,
        ...(isEdit && note.trim() ? { version_note: note.trim() } : {}),
      }
      return isEdit
        ? patchVersioned<Blueprint>(
            `/api/blueprints/${blueprint.id}/`,
            payload,
            opened
          )
        : api<Blueprint>("/api/blueprints/", {
            method: "POST",
            body: JSON.stringify(payload),
          })
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["blueprints"] })
      qc.invalidateQueries({ queryKey: ["blueprint", saved.id] })
      toast.success(
        isEdit && saved.version !== blueprint.version
          ? `Saved ${saved.name} as v${saved.version}`
          : isEdit
            ? `Updated ${saved.name}`
            : `Created ${saved.name}`
      )
      onSaved(saved)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
      className="@container grid gap-4"
    >
      <FormSection title="Blueprint" card>
        <div className="grid gap-3 @md:grid-cols-2">
          <FormText
            label="Name"
            required
            autoFocus={!isEdit}
            value={name}
            onChange={(v) => {
              setName(v)
              if (!slugDirty) setSlug(slugify(v))
            }}
            placeholder="Branch office"
            error={fieldErrors.name}
          />
          <FormText
            label="Slug"
            hint="URL-safe id"
            value={slug}
            onChange={(v) => {
              setSlugDirty(true)
              setSlug(slugify(v))
            }}
            mono
            error={fieldErrors.slug}
          />
        </div>
        <FormTextarea
          label="Description"
          value={description}
          onChange={setDescription}
          error={fieldErrors.description}
        />
        {siteSeparation && (
          <ScopeField
            value={isEdit ? (blueprint.owning_site?.id ?? null) : scope.scope}
            onChange={scope.setScope}
            locked={isEdit}
            error={fieldErrors.owning_site_id}
          />
        )}
        {isEdit && (
          <FormText
            label="Version note"
            value={note}
            onChange={setNote}
            placeholder="What changed"
            info="Kept with the new version when the contents change."
            error={fieldErrors.version_note}
          />
        )}
      </FormSection>
      <FormSection title="Contents" card>
        <SegmentedTabs
          label="Editor"
          items={[
            { value: "builder", label: "Builder" },
            { value: "yaml", label: "YAML" },
          ]}
          value={editor.mode}
          onValueChange={(m) => void editor.switchTo(m)}
        />
        {editor.mode === "yaml" ? (
          <Field
            label="YAML"
            error={fieldErrors.body}
            info="Parameters, then the objects to make. {{ name }} fills in a parameter."
          >
            <CodeEditor
              value={body}
              onChange={setBody}
              language="yaml"
              height="26rem"
              check={{ url: CHECK_URL, field: "body" }}
            />
          </Field>
        ) : (
          <BuilderPane
            editor={editor}
            site={isEdit ? (blueprint.owning_site?.id ?? null) : scope.scope}
            errors={contents?.errors ?? []}
            warnings={contents?.warnings}
            bodyError={fieldErrors.body}
            hasComments={/^\s*#/m.test(body)}
          />
        )}
        <p className="text-[12px] text-muted-foreground">
          {contents === null
            ? "Checking…"
            : contents.ok
              ? `Makes ${contents.summary_text || "nothing"}` +
                (contents.parameters.length
                  ? ` · asks ${contents.parameters.length} ${
                      contents.parameters.length === 1 ? "setting" : "settings"
                    }`
                  : "")
              : `${contents.errors.length} ${
                  contents.errors.length === 1 ? "problem" : "problems"
                }`}
        </p>
        {editor.mode === "yaml" && (
          <ErrorLines
            warning
            lines={contents?.warnings?.map((w) => `${w.where}: ${w.message}`)}
          />
        )}
      </FormSection>
      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={isEdit ? "Save changes" : "Create"}
      />
    </form>
  )
}

interface Editor {
  mode: Mode
  switchTo: (m: Mode) => Promise<void>
  doc: BlueprintDocument | null
  parseError: string | null
  edit: (doc: BlueprintDocument) => void
  /** Writes a pending builder change; the body it wrote, if any. */
  flush: () => Promise<string | null>
}

/** Builder or YAML over one body. The builder reads the body through the
 * server's parse/ and writes it back through dump/, a moment after the last
 * change, so the YAML stays the one source. */
function useEditorMode(body: string, setBody: (b: string) => void): Editor {
  const [mode, setMode] = useState<Mode>(storedMode)
  const [doc, setDoc] = useState<BlueprintDocument | null>(null)
  const [parseError, setParseError] = useState<string | null>(null)
  const pending = useRef<{ doc: BlueprintDocument; t: number } | null>(null)

  const parse = useCallback(async (text: string) => {
    try {
      const r = await api<{
        document: BlueprintDocument | null
        error: string | null
      }>("/api/blueprints/parse/", {
        method: "POST",
        body: JSON.stringify({ body: text }),
      })
      setDoc(r.document)
      setParseError(r.error)
    } catch (err) {
      setDoc(null)
      setParseError(apiErrorToast(err))
    }
  }, [])

  // Parse once when the form opens on the builder.
  const opened = useRef(false)
  useEffect(() => {
    if (opened.current) return
    opened.current = true
    if (mode === "builder") void parse(body)
  }, [mode, body, parse])

  const write = useCallback(
    async (d: BlueprintDocument): Promise<string | null> => {
      try {
        const r = await api<BlueprintDump>("/api/blueprints/dump/", {
          method: "POST",
          body: JSON.stringify({ document: d }),
        })
        setBody(r.body)
        return r.body
      } catch (err) {
        apiErrorToast(err)
        return null
      }
    },
    [setBody]
  )

  const flush = useCallback(async () => {
    const p = pending.current
    if (!p) return null
    clearTimeout(p.t)
    pending.current = null
    return write(p.doc)
  }, [write])

  const edit = useCallback(
    (d: BlueprintDocument) => {
      setDoc(d)
      if (pending.current) clearTimeout(pending.current.t)
      const t = window.setTimeout(() => {
        pending.current = null
        void write(d)
      }, 400)
      pending.current = { doc: d, t }
    },
    [write]
  )

  const switchTo = useCallback(
    async (m: Mode) => {
      if (m === mode) return
      try {
        localStorage.setItem(MODE_KEY, m)
      } catch {
        /* the choice is not remembered */
      }
      if (m === "yaml") {
        await flush()
      } else {
        await parse(body)
      }
      setMode(m)
    },
    [mode, flush, parse, body]
  )

  useEffect(
    () => () => {
      if (pending.current) clearTimeout(pending.current.t)
    },
    []
  )

  return { mode, switchTo, doc, parseError, edit, flush }
}

function BuilderPane({
  editor,
  site,
  errors,
  warnings,
  bodyError,
  hasComments,
}: {
  editor: Editor
  site: string | null
  errors: BlueprintCheck["errors"]
  warnings: BlueprintCheck["warnings"]
  bodyError?: string
  hasComments: boolean
}) {
  const kinds = useQuery({
    queryKey: ["blueprint-kinds"],
    queryFn: () => api<BlueprintKinds>("/api/blueprints/kinds/"),
    staleTime: Infinity,
  })
  if (editor.parseError)
    return (
      <div className="grid justify-items-start gap-2 text-[12px]">
        <p className="text-destructive">{editor.parseError}</p>
        <p className="text-muted-foreground">
          The Builder opens once the YAML reads.
        </p>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => void editor.switchTo("yaml")}
        >
          Fix in YAML
        </Button>
      </div>
    )
  if (kinds.isError) return <QueryError error={kinds.error} />
  if (!kinds.data || !editor.doc) return <Loading />
  return (
    <div className="grid gap-3">
      {hasComments && (
        <p className="text-[12px] text-muted-foreground">
          Changes here rewrite the YAML; its comments are dropped.
        </p>
      )}
      {bodyError && <p className="text-[12px] text-destructive">{bodyError}</p>}
      <BlueprintBuilder
        doc={editor.doc}
        onChange={editor.edit}
        kinds={kinds.data}
        errors={errors}
        warnings={warnings}
        site={site}
      />
    </div>
  )
}

/** The body's check, a moment after the last keystroke: what it makes. */
function useBodySummary(body: string): BlueprintCheck | null {
  const [found, setFound] = useState<BlueprintCheck | null>(null)
  useEffect(() => {
    let live = true
    const t = setTimeout(() => {
      api<BlueprintCheck>(CHECK_URL, {
        method: "POST",
        body: JSON.stringify({ body }),
      })
        .then((r) => live && setFound(r))
        .catch(() => live && setFound(null))
    }, 600)
    return () => {
      live = false
      clearTimeout(t)
    }
  }, [body])
  return found
}
