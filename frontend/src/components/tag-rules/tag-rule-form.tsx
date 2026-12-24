import { useMemo, useState } from "react"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { Plus, X } from "lucide-react"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import type {
  ComplianceField,
  ComplianceSeverity,
  Tag,
  TagRule,
  TagRulePreview,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import {
  blankRule,
  fromTreeWithPaths,
  hasText,
  nodeForPath,
  saysNotInstalled,
  toTree,
} from "@/lib/filter-expr"
import type {
  Expr,
  HasMatch,
  TreeGroup,
  TreeNode,
  VersionCond,
} from "@/lib/filter-expr"
import { useDebounced } from "@/lib/use-debounced"
import { useMe } from "@/lib/use-me"
import { patchVersioned, useOpened } from "@/lib/edit-conflict"
import {
  OneUserNote,
  PreviewNotes,
} from "@/components/compliance/compliance-shared"
import {
  SEVERITIES,
  useComplianceFields,
} from "@/components/compliance/rule-form"
import { VersionFields } from "@/components/compliance/has-match"
import { DataTable } from "@/components/data-table"
import { ExpressionBuilder, MAX_GROUPS } from "@/components/filter-expression"
import type { FieldSpec } from "@/components/filter-expression"
import {
  Field,
  FormCheckbox,
  FormFooter,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  FormTextarea,
} from "@/components/forms"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"

import { previewColumns } from "./preview-columns"

interface Step {
  key: number
  version: VersionCond | null
  tagIds: number[]
}

let lastKey = 0
const step = (version: VersionCond | null, tagIds: number[] = []): Step => ({
  key: ++lastKey,
  version,
  tagIds,
})

const TYPES = [
  { value: "device", label: "Device" },
  { value: "virtualmachine", label: "Virtual machine" },
]

/** A new rule starts where most do: a program that is installed. */
const firstRow = (): TreeGroup => ({
  kind: "group",
  id: -1,
  op: "and",
  items: [{ ...blankRule(), field: "package", cmp: "has", match: {} }],
})

/** The one condition version steps belong to: an installed package or software. */
function versionedMatch(
  e: Expr | null
): { field: string; match: HasMatch } | null {
  const hits: { field: string; match: HasMatch }[] = []
  const walk = (x: Expr) => {
    if (x.kind === "group") x.terms.forEach(walk)
    else if (
      x.kind === "has" &&
      !x.negated &&
      ["package", "software", "dotnet"].includes(x.field)
    )
      hits.push(x)
  }
  if (e) walk(e)
  return hits.length === 1 ? hits[0] : null
}

/** The tree without the version of its programs: the rows below have it. */
function withoutVersion(n: TreeGroup): TreeGroup {
  const one = (it: TreeNode): TreeNode => {
    if (it.kind === "group") return withoutVersion(it)
    if (!it.match?.version) return it
    const { version: _gone, ...match } = it.match
    return { ...it, match }
  }
  return { ...n, items: n.items.map(one) }
}

export function TagRuleForm({
  rule,
  onSaved,
  onCancel,
}: {
  rule?: TagRule
  onSaved: (rule: TagRule) => void
  onCancel: () => void
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const opened = useOpened(rule)
  const [types, setTypes] = useState<string[]>(
    () =>
      rule?.object_types ??
      TYPES.map((t) => t.value).filter((t) => canDo(t, "change"))
  )
  const [tree, setTree] = useState<TreeGroup>(() =>
    rule ? (toTree(rule.condition, MAX_GROUPS) ?? firstRow()) : firstRow()
  )
  const [steps, setSteps] = useState<Step[]>(
    () =>
      rule?.steps.map((s) =>
        step(
          s.version,
          s.tags.map((t) => t.id)
        )
      ) ?? [step(null)]
  )
  const [name, setName] = useState(rule?.name ?? "")
  const [description, setDescription] = useState(rule?.description ?? "")
  const [enabled, setEnabled] = useState(rule?.enabled ?? true)
  const [keep, setKeep] = useState(rule?.keep ?? false)
  const [takeOver, setTakeOver] = useState(rule?.take_over ?? false)
  const [severity, setSeverity] = useState<ComplianceSeverity | null>(
    rule?.not_allowed?.severity ?? null
  )
  const [errors, setErrors] = useState<Record<string, unknown>>({})

  const fieldsQ = useComplianceFields(types)
  const fields = useMemo(() => fieldsQ.data?.fields ?? [], [fieldsQ.data])
  const { expr, paths } = fromTreeWithPaths(tree)
  const target = versionedMatch(expr)
  const byVersion = steps.some((s) => s.version)
  const suggested = nameFor(expr)
  const body = {
    name: name.trim() || suggested,
    description,
    enabled,
    object_types: types,
    condition: expr,
    keep,
    take_over: takeOver,
    // Left out for who can't see compliance rules: then nothing changes there.
    ...(canDo("compliancerule", "view")
      ? { not_allowed_severity: severity }
      : {}),
    steps: steps.map((s) => ({ version: s.version, tag_ids: s.tagIds })),
  }

  const save = useMutation({
    mutationFn: () =>
      rule
        ? patchVersioned<TagRule>(`/api/tag-rules/${rule.id}/`, body, opened)
        : api<TagRule>("/api/tag-rules/", {
            method: "POST",
            body: JSON.stringify(body),
          }),
    onSuccess: (saved) => {
      void qc.invalidateQueries({ queryKey: ["tag-rules"] })
      void qc.invalidateQueries({ queryKey: ["tag-rule"] })
      toast.success(`Saved ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 400) {
        setErrors(err.body as Record<string, unknown>)
        if (
          ![
            "condition",
            "steps",
            "name",
            "object_types",
            "not_allowed_severity",
          ].some((k) => k in (err.body as object))
        )
          apiErrorToast(err)
        else toast.error("Fix the marked fields.")
      } else apiErrorToast(err)
    },
  })

  const conditionErrors = new Map<number, string>()
  if (Array.isArray(errors.condition))
    for (const e of errors.condition as { path: string; detail: string }[]) {
      const at = nodeForPath(paths, e.path)
      if (at !== undefined) conditionErrors.set(at, e.detail)
    }
  const setStep = (key: number, patch: Partial<Step>) => {
    setErrors((e) => ({ ...e, steps: undefined }))
    setSteps(steps.map((s) => (s.key === key ? { ...s, ...patch } : s)))
  }
  const versionPart = (fields as ComplianceField[])
    .find((f) => f.key === target?.field)
    ?.parts?.find((p) => p.kind === "version")

  const splitByVersion = () => {
    const had = target?.match.version as VersionCond | undefined
    setTree(withoutVersion(tree))
    setSteps([
      step(had ?? { cmp: "lte", value: "" }, steps[0]?.tagIds),
      step({ cmp: "gt", value: "" }),
    ])
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
      className="@container grid gap-4"
    >
      <FormSection title="Which hosts" card>
        <Field
          label="Object types"
          required
          group
          error={textOf(errors.object_types)}
        >
          <ToggleGroup
            type="multiple"
            variant="outline"
            size="sm"
            value={types}
            onValueChange={(next) => next.length && setTypes(next)}
            aria-label="Object types"
          >
            {TYPES.map((t) => (
              <ToggleGroupItem
                key={t.value}
                value={t.value}
                disabled={!canDo(t.value, "change")}
                className="px-3 whitespace-nowrap"
              >
                {t.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </Field>
        <Field label="Where" required group>
          <ExpressionBuilder
            fields={fields as FieldSpec[]}
            value={tree}
            onChange={(t) => {
              setTree(t)
              setErrors((e) => ({ ...e, condition: undefined }))
            }}
            types={types}
            errors={conditionErrors}
            refs={rule?.refs}
          />
        </Field>
      </FormSection>

      <FormSection title="Which tag" card>
        {steps.map((s) => (
          <div key={s.key} className="flex flex-wrap items-start gap-3">
            {s.version && versionPart && target && (
              <div className="group/version flex w-96 flex-wrap items-center gap-1.5">
                <VersionFields
                  part={versionPart}
                  value={s.version}
                  onChange={(v) => v && setStep(s.key, { version: v })}
                  ask={{ field: target.field, types, match: target.match }}
                  required
                />
              </div>
            )}
            <div className="min-w-0 flex-1">
              <FormTags
                label={byVersion ? "Tag" : "Add tag"}
                value={s.tagIds}
                onChange={(tagIds) => setStep(s.key, { tagIds })}
                creatable
              />
            </div>
            {byVersion && steps.length > 1 && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-8 w-8 text-muted-foreground hover:text-foreground"
                aria-label="Remove row"
                onClick={() => setSteps(steps.filter((x) => x !== s))}
              >
                <X className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>
        ))}
        {!!errors.steps && (
          <p className="text-[12px] text-destructive">{textOf(errors.steps)}</p>
        )}
        {byVersion ? (
          <div className="flex flex-wrap items-center gap-1">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() =>
                setSteps([...steps, step({ cmp: "gte", value: "" })])
              }
            >
              <Plus className="h-3.5 w-3.5" /> Version
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setSteps([step(null, steps[0].tagIds)])}
            >
              One tag for all versions
            </Button>
            <span className="text-[12px] text-muted-foreground">
              The first row that fits is used.
            </span>
          </div>
        ) : (
          target && (
            <div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={splitByVersion}
              >
                <Plus className="h-3.5 w-3.5" /> Different tags by version
              </Button>
            </div>
          )
        )}
      </FormSection>

      {(rule?.not_allowed
        ? canDo("compliancerule", "change")
        : canDo("compliancerule", "add")) && (
        <FormSection title="Compliance" card>
          <FormCheckbox
            label="Also not allowed"
            info="Makes a compliance rule that fails on the same hosts. It follows this rule until you change what it looks for."
            checked={severity !== null}
            onChange={(on) => setSeverity(on ? "warning" : null)}
          />
          {severity && (
            <FormSelect
              label="Severity"
              value={severity}
              onChange={(v) => setSeverity(v as ComplianceSeverity)}
              options={SEVERITIES}
            />
          )}
          {!!errors.not_allowed_severity && (
            <p className="text-[12px] text-destructive">
              {textOf(errors.not_allowed_severity)}
            </p>
          )}
        </FormSection>
      )}

      <Preview
        body={{ ...body, id: rule?.id }}
        ready={expr !== null && steps.every((s) => s.tagIds.length > 0)}
      />

      <FormSection title="Rule" card>
        <FormText
          label="Name"
          value={name}
          onChange={setName}
          placeholder={suggested}
          error={textOf(errors.name)}
        />
        <FormTextarea
          label="Description"
          value={description}
          onChange={setDescription}
          rows={2}
        />
        <FormCheckbox
          label="Keep the tag when it no longer matches"
          checked={keep}
          onChange={setKeep}
        />
        <FormCheckbox
          label="Also remove the tag where it was set by hand"
          info="Only from hosts the rule looked at and that don't match. The preview lists them."
          checked={takeOver}
          onChange={setTakeOver}
        />
        <FormCheckbox label="On" checked={enabled} onChange={setEnabled} />
      </FormSection>

      <FormFooter
        writes="POST /api/tag-rules/"
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={rule ? "Save rule" : "Create rule"}
      />
    </form>
  )
}

/** "TeamViewer* is installed" for a rule nobody named. */
function nameFor(expr: Expr | null): string {
  const first = expr?.kind === "group" ? expr.terms[0] : expr
  if (first?.kind !== "has") return "Tag rule"
  const what = hasText(first).slice(0, 80)
  return what || "Tag rule"
}

/** The first message of a field error, however deep it sits. */
function textOf(e: unknown): string | undefined {
  if (typeof e === "string") return e
  if (Array.isArray(e))
    return e.map(textOf).filter(Boolean).join(" ") || undefined
  if (e && typeof e === "object") return textOf(Object.values(e))
  return undefined
}

const hosts = (n: number) =>
  `${n.toLocaleString()} ${n === 1 ? "host" : "hosts"}`

/** "Would tag 14 hosts", with the hosts and what else the tag is used for. Only hosts
 * you may change; never blocks saving. */
function Preview({
  body,
  ready,
}: {
  body: {
    steps: { version: VersionCond | null; tag_ids: number[] }[]
  } & Record<string, unknown>
  ready: boolean
}) {
  const key = useDebounced(
    JSON.stringify({ ...body, name: undefined, description: undefined }),
    500
  )
  const q = useQuery({
    queryKey: ["tag-rule-preview", key],
    queryFn: () =>
      api<TagRulePreview>("/api/tag-rules/preview/", {
        method: "POST",
        body: key,
      }),
    enabled: ready,
    retry: false,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
  })
  const tagsQ = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => api<{ results: Tag[] }>("/api/tags/"),
    enabled: false,
  })
  const tags = useMemo(
    () => new Map((tagsQ.data?.results ?? []).map((t) => [String(t.id), t])),
    [tagsQ.data]
  )
  const columns = useMemo(() => previewColumns(tags), [tags])
  const uses = [
    ...new Set(
      Object.values(q.data?.uses ?? {}).flatMap((u) => u.map((x) => x.label))
    ),
  ]
  return (
    <div
      className="space-y-3 rounded-lg border border-border bg-card px-4 py-3 text-[13px]"
      data-testid="tag-rule-preview"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-[11px] font-semibold tracking-wide whitespace-nowrap uppercase">
          Preview
        </span>
        {!ready ? (
          <span className="text-muted-foreground">
            Choose what to look for and a tag.
          </span>
        ) : q.isError ? (
          <span className="text-muted-foreground">
            {previewError(q.error) ?? "Fix the rule to preview it."}
          </span>
        ) : q.data?.error ? (
          <Badge variant="destructive">{q.data.error}</Badge>
        ) : q.data ? (
          <>
            <span className="font-medium whitespace-nowrap">
              Would tag {hosts(q.data.tag)}
            </span>
            {q.data.untag > 0 && (
              <span className="whitespace-nowrap">
                and remove tags from {hosts(q.data.untag)}
              </span>
            )}
            {q.data.not_checked > 0 && (
              <span className="whitespace-nowrap text-muted-foreground">
                {q.data.not_checked.toLocaleString()} not checked
              </span>
            )}
          </>
        ) : (
          <span className="text-muted-foreground">Counting…</span>
        )}
      </div>
      {saysNotInstalled(body.condition as Expr | null) && <OneUserNote />}
      {ready && !q.isError && <PreviewNotes notes={q.data?.notes ?? []} />}
      {ready && uses.length > 0 && (
        <p className="text-muted-foreground">Also used by {uses.join(", ")}.</p>
      )}
      {ready && !q.isError && !!q.data?.hosts.length && (
        <DataTable
          data={q.data.hosts}
          columns={columns}
          flexColumn="found"
          embedded
        />
      )}
    </div>
  )
}

/** What the server says is wrong with the tags: worth reading before saving. */
function previewError(err: unknown): string | undefined {
  if (!(err instanceof ApiError) || err.status !== 400) return undefined
  const body = err.body as Record<string, unknown>
  return "steps" in body && !("condition" in body)
    ? textOf(body.steps)
    : undefined
}
