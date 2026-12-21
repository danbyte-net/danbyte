import { useEffect, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  Blueprint,
  BlueprintCheck,
  BlueprintWritePayload,
} from "@/lib/api"
import {
  Field,
  FormFooter,
  FormSection,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { CodeEditor } from "@/components/code-editor"

// Add / edit a blueprint: its name and the YAML body. The body is checked as
// you type; saving runs the same check (docs/features/blueprints.md).

/** What a new blueprint starts with: one of each common piece, so the
 * shape is on screen instead of in the docs. */
export const STARTER_BODY = `parameters:
  code:
    type: text
    label: Site code
    default: A
  mgmt:
    type: prefix
    label: Management prefix
    default: 10.0.0.0/24

objects:
  - rack: {ref: r1, name: "{{ code }}-R1", u_height: 42}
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

export interface BlueprintFormProps {
  blueprint?: Blueprint
  onSaved: (b: Blueprint) => void
  onCancel: () => void
}

export function BlueprintForm({
  blueprint,
  onSaved,
  onCancel,
}: BlueprintFormProps) {
  const isEdit = !!blueprint
  const qc = useQueryClient()
  const { fieldErrors, handleApiError } = useFieldErrors()
  const [name, setName] = useState(blueprint?.name ?? "")
  const [slug, setSlug] = useState(blueprint?.slug ?? "")
  const [slugDirty, setSlugDirty] = useState(isEdit)
  const [description, setDescription] = useState(blueprint?.description ?? "")
  const [body, setBody] = useState(blueprint?.body ?? STARTER_BODY)
  const contents = useBodySummary(body)

  const save = useMutation({
    mutationFn: () => {
      const payload: BlueprintWritePayload = {
        name,
        slug: slug || undefined,
        description,
        body,
      }
      return api<Blueprint>(
        isEdit ? `/api/blueprints/${blueprint.id}/` : "/api/blueprints/",
        {
          method: isEdit ? "PATCH" : "POST",
          body: JSON.stringify(payload),
        }
      )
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
      </FormSection>
      <FormSection title="Contents" card>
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
      </FormSection>
      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={isEdit ? "Save changes" : "Create"}
      />
    </form>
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
