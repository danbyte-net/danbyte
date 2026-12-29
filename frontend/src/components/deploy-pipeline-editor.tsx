import { useMemo, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from "@dnd-kit/core"
import type { DragEndEvent } from "@dnd-kit/core"
import {
  SortableContext,
  arrayMove,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import { GripVertical, Plus, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { api, ApiError, itemErrors } from "@/lib/api"
import { patchVersioned, useOpened } from "@/lib/edit-conflict"
import type {
  AutomationTarget,
  DeployPipeline,
  DeployPipelineCode,
  DeployPipelineWritePayload,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { pipelineToYaml } from "@/lib/pipeline-code"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  CheckList,
  Field,
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormFooter,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { AutomationTargetPicker } from "@/components/automation-target-picker"
import { FileViewer } from "@/components/file-viewer"
import { IconTip } from "@/components/icon-tip"
import { PIPELINE_OBJECT_TYPES } from "@/components/deploy-pipeline-status"

interface DraftStep {
  key: string
  target: string | null
  stop_on_failure: boolean
  wait_for_result: boolean
  timeout_minutes: string
}

type StepErrors = Record<string, string>[]

let seq = 0
const newKey = () => `s${++seq}`

const blankStep = (): DraftStep => ({
  key: newKey(),
  target: null,
  stop_on_failure: true,
  wait_for_result: false,
  timeout_minutes: "30",
})

function draftFrom(p?: DeployPipeline): DraftStep[] {
  if (!p || p.steps.length === 0) return [blankStep()]
  return p.steps.map((s) => ({
    key: newKey(),
    target: s.target,
    stop_on_failure: s.stop_on_failure,
    wait_for_result: s.wait_for_result,
    timeout_minutes: String(s.timeout_minutes),
  }))
}

/** A new kind of target sets *Wait for result*: on for AWX, off for the rest,
 * as a kind that can't wait is refused. */
export function waitFor(
  before: string | undefined,
  after: string | undefined
): Partial<DraftStep> {
  if (!after || after === before) return {}
  return { wait_for_result: after === "awx" }
}

/** What the step's target kind means for the step, in a few words. */
function kindNote(t: AutomationTarget | undefined): string | undefined {
  if (!t) return undefined
  if (t.kind === "script")
    return `Runs ${t.script_name ?? "a script"}; the next step starts when it ends.`
  if (t.kind === "webhook")
    return "Signed POST; done once accepted, or when its result is reported."
  return "Starts a job in AWX; done once started, or when the job ends."
}

export interface DeployPipelineEditorProps {
  pipeline?: DeployPipeline
  onSaved: (p: DeployPipeline) => void
  onCancel: () => void
}

/** Create or edit a pipeline, laid out like the other edit forms: the
 * pipeline and its YAML in one column, the steps in the other, the footer's
 * Save pinned to the bottom. */
export function DeployPipelineEditor({
  pipeline,
  onSaved,
  onCancel,
}: DeployPipelineEditorProps) {
  const isEdit = !!pipeline
  const opened = useOpened(pipeline)
  const qc = useQueryClient()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  const [stepErrors, setStepErrors] = useState<StepErrors>([])

  const [name, setName] = useState(pipeline?.name ?? "")
  const [objectType, setObjectType] = useState(
    pipeline?.object_types[0] ?? "device"
  )
  const [description, setDescription] = useState(pipeline?.description ?? "")
  const [autoOnChange, setAutoOnChange] = useState(
    pipeline?.auto_on_change ?? false
  )
  const [enabled, setEnabled] = useState(pipeline?.enabled ?? true)
  const [roles, setRoles] = useState<string[]>(pipeline?.roles ?? [])
  const [steps, setSteps] = useState<DraftStep[]>(() => draftFrom(pipeline))

  const targets = useQuery({
    queryKey: ["automation-targets", "enabled"],
    queryFn: () => apiAll<AutomationTarget>("/api/automation-targets/"),
    staleTime: 60_000,
  })
  const byId = useMemo(
    () => new Map((targets.data?.results ?? []).map((t) => [t.id, t])),
    [targets.data]
  )
  const roleOptions = useQuery({
    queryKey: ["device-roles-picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string; color?: string }>(
        "/api/device-roles/?picker=1"
      ),
    staleTime: 10 * 60_000,
  })

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    })
  )
  const onDragEnd = (e: DragEndEvent) => {
    const { active, over } = e
    if (!over || active.id === over.id) return
    setSteps((prev) => {
      const from = prev.findIndex((s) => s.key === active.id)
      const to = prev.findIndex((s) => s.key === over.id)
      if (from < 0 || to < 0) return prev
      return arrayMove(prev, from, to)
    })
    setStepErrors([])
  }
  const patch = (key: string, p: Partial<DraftStep>) =>
    setSteps((prev) => prev.map((s) => (s.key === key ? { ...s, ...p } : s)))

  const code: DeployPipelineCode = {
    name: name.trim() || "Untitled",
    description: description.trim() || undefined,
    object_types: [objectType],
    auto_on_change: autoOnChange,
    enabled,
    roles: (roleOptions.data?.results ?? [])
      .filter((r) => roles.includes(r.id))
      .map((r) => r.name),
    steps: steps.map((s) => ({
      target: (s.target && byId.get(s.target)?.name) || "(pick a target)",
      stop_on_failure: s.stop_on_failure,
      wait_for_result: s.wait_for_result,
      timeout_minutes: Number(s.timeout_minutes) || 30,
    })),
  }
  const yaml = pipelineToYaml(code)

  const save = useMutation({
    mutationFn: () => {
      const payload: DeployPipelineWritePayload = {
        name: name.trim(),
        description: description.trim(),
        object_types: [objectType],
        auto_on_change: autoOnChange,
        enabled,
        roles,
        steps: steps.map((s) => ({
          target: s.target ?? "",
          stop_on_failure: s.stop_on_failure,
          wait_for_result: s.wait_for_result,
          timeout_minutes: Number(s.timeout_minutes) || 30,
        })),
      }
      return isEdit
        ? patchVersioned<DeployPipeline>(
            `/api/deploy-pipelines/${pipeline.id}/`,
            payload,
            opened
          )
        : api<DeployPipeline>("/api/deploy-pipelines/", {
            method: "POST",
            body: JSON.stringify(payload),
          })
    },
    onSuccess: (saved) => {
      reset()
      setStepErrors([])
      qc.invalidateQueries({ queryKey: ["deploy-pipelines"] })
      qc.invalidateQueries({ queryKey: ["deploy-pipeline", saved.id] })
      toast.success(isEdit ? `Saved ${saved.name}` : `Created ${saved.name}`)
      onSaved(saved)
    },
    onError: (err) => {
      const raw =
        err instanceof ApiError && err.body && typeof err.body === "object"
          ? itemErrors((err.body as { steps?: unknown }).steps)
          : null
      if (raw) {
        setStepErrors(
          raw.map((e) => {
            const out: Record<string, string> = {}
            if (e && typeof e === "object")
              for (const [k, v] of Object.entries(e))
                out[k] = Array.isArray(v) ? String(v[0]) : String(v)
            return out
          })
        )
      } else setStepErrors([])
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  // Per-step errors show on their rows; only a message about the list as a
  // whole shows above it.
  const stepsError = stepErrors.some((e) => Object.keys(e).length)
    ? undefined
    : fieldErrors.steps

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <FormColumns>
        <FormColumn>
          <FormSection title="Pipeline" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Name"
                required
                autoFocus={!isEdit}
                value={name}
                onChange={setName}
                error={fieldErrors.name}
              />
              <FormSelect
                label="Applies to"
                value={objectType}
                onChange={(v) => setObjectType(v ?? "device")}
                options={PIPELINE_OBJECT_TYPES}
                error={fieldErrors.object_types}
              />
            </div>
            <FormTextarea
              label="Description"
              rows={2}
              value={description}
              onChange={setDescription}
              error={fieldErrors.description}
            />
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              <FormCheckbox
                label="Enabled"
                checked={enabled}
                onChange={setEnabled}
              />
              <FormCheckbox
                label="Run on change"
                checked={autoOnChange}
                onChange={setAutoOnChange}
                info="Runs when a matching object is saved, as the change's author."
              />
            </div>
          </FormSection>

          <FormSection title="Default for roles" card>
            <Field
              label="Roles"
              info="The Deploy dialog preselects this pipeline for a device or VM with one of these roles."
              error={fieldErrors.roles}
              group
            >
              <CheckList
                options={(roleOptions.data?.results ?? []).map((r) => ({
                  value: r.id,
                  label: r.name,
                  color: r.color ?? null,
                }))}
                value={roles}
                onChange={setRoles}
                empty="No roles."
              />
            </Field>
          </FormSection>

          <FormSection title="As code" card>
            <FileViewer
              text={yaml}
              filename={`${code.name.replace(/[^\w.() -]+/g, "_")}.yaml`}
              language="yaml"
              height="fit"
              storageKey="pipeline-code"
              label="Pipeline as code"
            />
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Steps" card>
            <DndContext
              sensors={sensors}
              collisionDetection={closestCenter}
              onDragEnd={onDragEnd}
            >
              <SortableContext
                items={steps.map((s) => s.key)}
                strategy={verticalListSortingStrategy}
              >
                <ol className="grid gap-2">
                  {steps.map((s, i) => (
                    <StepRow
                      key={s.key}
                      step={s}
                      index={i}
                      target={s.target ? byId.get(s.target) : undefined}
                      errors={stepErrors[i] ?? {}}
                      canRemove={steps.length > 1}
                      onChange={(p) =>
                        patch(s.key, {
                          ...p,
                          ...waitFor(
                            s.target ? byId.get(s.target)?.kind : undefined,
                            p.target ? byId.get(p.target)?.kind : undefined
                          ),
                        })
                      }
                      onRemove={() => {
                        setSteps((prev) => prev.filter((x) => x.key !== s.key))
                        setStepErrors([])
                      }}
                    />
                  ))}
                </ol>
              </SortableContext>
            </DndContext>
            {stepsError && (
              <p className="text-xs text-destructive">{stepsError}</p>
            )}
            <div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setSteps((prev) => [...prev, blankStep()])}
              >
                <Plus className="size-3.5" /> Add step
              </Button>
            </div>
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={isEdit ? "Save pipeline" : "Create pipeline"}
      />
    </form>
  )
}

function StepRow({
  step,
  index,
  target,
  errors,
  canRemove,
  onChange,
  onRemove,
}: {
  step: DraftStep
  index: number
  target: AutomationTarget | undefined
  errors: Record<string, string>
  canRemove: boolean
  onChange: (p: Partial<DraftStep>) => void
  onRemove: () => void
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id: step.key })
  const waitable = target?.kind === "webhook" || target?.kind === "awx"
  return (
    <li
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={cn(
        "grid grid-cols-[auto_minmax(0,1fr)_auto] gap-x-3 gap-y-2 rounded-md border border-border bg-card p-3",
        isDragging && "relative z-10 shadow-sm"
      )}
    >
      <div className="flex items-center gap-1.5 self-start pt-6">
        <button
          type="button"
          className="cursor-grab touch-none text-muted-foreground hover:text-foreground"
          aria-label={`Drag step ${index + 1}`}
          {...attributes}
          {...listeners}
        >
          <GripVertical className="size-4" />
        </button>
        <Badge variant="secondary" className="num min-w-6 justify-center">
          {index + 1}
        </Badge>
      </div>
      <AutomationTargetPicker
        label="Target"
        required
        value={step.target}
        onChange={(v) => onChange({ target: v })}
        error={errors.target}
        info={kindNote(target)}
      />
      <div className="self-start pt-6">
        <IconTip label={`Remove step ${index + 1}`}>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="h-7 w-7 text-muted-foreground hover:text-destructive"
            disabled={!canRemove}
            onClick={onRemove}
          >
            <Trash2 className="size-4" />
          </Button>
        </IconTip>
      </div>
      <div className="col-start-2 col-end-4 flex flex-wrap items-center gap-x-6 gap-y-2">
        <FormCheckbox
          label="Stop on failure"
          checked={step.stop_on_failure}
          onChange={(v) => onChange({ stop_on_failure: v })}
          info="Off: the next step still starts. The run still ends failed."
        />
        <FormCheckbox
          label="Wait for result"
          checked={target?.kind === "script" ? true : step.wait_for_result}
          disabled={!waitable}
          info={
            target?.kind === "script"
              ? "A script step always waits for its run to end."
              : target?.kind === "awx"
                ? "The next step starts when the job in AWX has ended."
                : "The runner posts its result to /api/deploy-runs/<id>/result/."
          }
          onChange={(v) => onChange({ wait_for_result: v })}
        />
        {target && (
          <Badge variant="outline" className="ml-auto text-[10px]">
            {target.kind_display}
          </Badge>
        )}
      </div>
      {errors.wait_for_result && (
        <p className="col-start-2 col-end-4 text-xs text-destructive">
          {errors.wait_for_result}
        </p>
      )}
      {waitable && step.wait_for_result && (
        <div className="col-start-2 w-40">
          <FormText
            label="Timeout, minutes"
            type="number"
            min={1}
            value={step.timeout_minutes}
            onChange={(v) => onChange({ timeout_minutes: v })}
            error={errors.timeout_minutes}
          />
        </div>
      )}
    </li>
  )
}
