import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react"

import type {
  BlueprintDocument,
  BlueprintError,
  BlueprintKinds,
} from "@/lib/api"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Badge } from "@/components/ui/badge"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { FormCheckbox, FormSelect, FormText } from "@/components/forms"
import { EmptyState } from "@/components/empty-state"
import { KIND_ONE } from "@/components/blueprints/kinds"
import { IncludeCard } from "@/components/blueprints/include-entry"
import {
  SUB_KEYS,
  editableEntry,
  editableInclude,
  editableParameter,
  errorsByPlace,
  fromText,
  newEntry,
  refsBefore,
  renameKey,
  setKey,
  toText,
} from "@/components/blueprints/builder-model"
import type { Spec } from "@/components/blueprints/builder-model"

// The Builder: the same blueprint body as the YAML editor, edited through
// forms. Fields come from the schema's key lists (GET /api/blueprints/kinds/),
// so a key added there shows up here as a plain field. Errors are the server
// check's, put on the entry they belong to (docs/features/blueprints.md).

const TYPE_LABEL: Record<string, string> = {
  text: "Text",
  integer: "Number",
  boolean: "Yes / no",
  choice: "Choice",
  prefix: "Prefix",
  ip: "IP address",
  object: "Object",
}

/** The fields that need more than their own name. */
const FIELD_LABEL: Record<string, string> = {
  grid_width: "Width (cells)",
  grid_height: "Height (cells)",
  cell_mm: "Cell size (mm)",
  ceiling_mm: "Ceiling height (mm)",
  x: "X (cells)",
  y: "Y (cells)",
  step_x: "Next copy, X (cells)",
  step_y: "Next copy, Y (cells)",
  faces: "Front faces",
  points: "Points (cells)",
  elevation_mm: "Height (mm)",
  width_mm: "Width (mm)",
  side_height_mm: "Side height (mm)",
}

/** By `kind.field`. */
const FIELD_INFO: Record<string, string> = {
  "floor_plan.cell_mm": "600 when empty.",
  "tile.x": "The left edge of the rack, from the left edge of the plan.",
  "tile.y": "The top edge of the rack, from the top edge of the plan.",
  "tile.step_x": "With a count: how much further right each copy stands.",
  "tile.step_y": "With a count: how much further down each copy stands.",
  "tray.points": "The corners of the tray, as x,y from the top left corner.",
  "tray.tray_type": "The site's default type when empty.",
  "cable.floor_plan": "Runs the cable over the trays of this plan.",
}

function label(key: string): string {
  if (key in FIELD_LABEL) return FIELD_LABEL[key]
  const s = key.replace(/_/g, " ")
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export interface BuilderProps {
  doc: BlueprintDocument
  onChange: (doc: BlueprintDocument) => void
  kinds: BlueprintKinds
  errors: BlueprintError[]
  /** What doesn't stop it, such as a rack outside its floor plan. */
  warnings?: BlueprintError[]
  /** The blueprint's own site; null (or left out) when it is global. Its
   * includes may use global blueprints and that site's. */
  site?: string | null
}

export function BlueprintBuilder({
  doc,
  onChange,
  kinds,
  errors,
  warnings = [],
  site = null,
}: BuilderProps) {
  const placed = errorsByPlace(errors)
  const warned = errorsByPlace(warnings)
  const params = doc.parameters
  const objects = doc.objects
  const setParams = (p: Spec) => onChange({ ...doc, parameters: p })
  const setObjects = (o: unknown[]) => onChange({ ...doc, objects: o })

  // Placeholders the fields can offer: {{ name }} per parameter, by type.
  const paramsOf = (pred: (spec: Spec) => boolean) =>
    Object.entries(params)
      .filter(([, s]) => typeof s === "object" && s && pred(s as Spec))
      .map(([n]) => n)

  return (
    <div className="grid gap-4">
      {placed.body.length > 0 && <ErrorLines lines={placed.body} />}
      <section className="grid gap-2">
        <header className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-medium whitespace-nowrap">Settings</h3>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={Object.keys(params).length >= kinds.max_parameters}
            onClick={() => {
              let n = Object.keys(params).length + 1
              while (`setting${n}` in params) n++
              setParams({
                ...params,
                [`setting${n}`]: { type: "text", label: `Setting ${n}` },
              })
            }}
          >
            <Plus className="h-3.5 w-3.5" /> Add setting
          </Button>
        </header>
        {Object.keys(params).length === 0 ? (
          <p className="text-[12px] text-muted-foreground">
            No settings: the blueprint deploys the same everywhere.
          </p>
        ) : (
          Object.entries(params).map(([name, spec], i) =>
            editableParameter(spec, kinds) ? (
              <ParameterRow
                // By position: renaming must not remount the row mid-typing.
                key={i}
                name={name}
                spec={spec as Spec}
                kinds={kinds}
                errors={placed.parameters[name]}
                onRename={(to) => {
                  if (!(to in params)) setParams(renameKey(params, name, to))
                }}
                onChange={(s) => setParams({ ...params, [name]: s })}
                onRemove={() => {
                  const next = { ...params }
                  delete next[name]
                  setParams(next)
                }}
              />
            ) : (
              <ReadOnly
                key={i}
                title={name}
                value={spec}
                errors={placed.parameters[name]}
              />
            )
          )
        )}
      </section>
      <section className="grid gap-2">
        <header className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-medium whitespace-nowrap">Objects</h3>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button type="button" size="sm" variant="outline">
                <Plus className="h-3.5 w-3.5" /> Add object
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {Object.keys(kinds.kinds).map((k) => (
                <DropdownMenuItem
                  key={k}
                  onSelect={() =>
                    setObjects([
                      ...objects,
                      { [k]: newEntry(k, objects, kinds) },
                    ])
                  }
                >
                  {KIND_ONE[k] ?? label(k)}
                </DropdownMenuItem>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onSelect={() =>
                  setObjects([
                    ...objects,
                    { include: newEntry("include", objects, kinds) },
                  ])
                }
              >
                Include a blueprint
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </header>
        {objects.length === 0 ? (
          <EmptyState title="Nothing to make yet.">
            Add a rack, a device or a VLAN to start.
          </EmptyState>
        ) : (
          objects.map((entry, i) => {
            const ok = editableEntry(entry, kinds)
            const move = (to: number) => {
              const next = [...objects]
              const [it] = next.splice(i, 1)
              next.splice(to, 0, it)
              setObjects(next)
            }
            const tools = (
              <EntryTools
                index={i}
                last={objects.length - 1}
                onMove={move}
                onRemove={() => setObjects(objects.filter((_, j) => j !== i))}
              />
            )
            const inc = editableInclude(entry)
            if (inc)
              return (
                <IncludeCard
                  key={i}
                  index={i}
                  site={site}
                  spec={inc}
                  paramsOf={paramsOf}
                  errors={<ErrorLines lines={placed.objects[i]} />}
                  tools={tools}
                  onChange={(s) => {
                    const next = [...objects]
                    next[i] = { include: s }
                    setObjects(next)
                  }}
                />
              )
            if (!ok)
              return (
                <ReadOnly
                  key={i}
                  title={`#${i + 1}`}
                  value={entry}
                  errors={placed.objects[i]}
                  tools={tools}
                />
              )
            const [kind, spec] = ok
            return (
              <EntryCard
                key={i}
                index={i}
                kind={kind}
                spec={spec}
                kinds={kinds}
                refs={refsBefore(objects, i)}
                paramsOf={paramsOf}
                errors={placed.objects[i]}
                warnings={warned.objects[i]}
                tools={tools}
                onChange={(s) => {
                  const next = [...objects]
                  next[i] = { [kind]: s }
                  setObjects(next)
                }}
              />
            )
          })
        )}
      </section>
    </div>
  )
}

export function ErrorLines({
  lines,
  warning,
}: {
  lines?: string[]
  warning?: boolean
}) {
  if (!lines?.length) return null
  return (
    <ul
      className={cn(
        "grid gap-0.5 text-[12px]",
        warning ? "text-amber-700 dark:text-amber-400" : "text-destructive"
      )}
    >
      {lines.map((l, i) => (
        <li key={i}>{l}</li>
      ))}
    </ul>
  )
}

function IconButton({
  label: text,
  onClick,
  disabled,
  children,
}: {
  label: string
  onClick: () => void
  disabled?: boolean
  children: React.ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          type="button"
          size="icon"
          variant="ghost"
          className="h-7 w-7"
          aria-label={text}
          disabled={disabled}
          onClick={onClick}
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent variant="panel">{text}</TooltipContent>
    </Tooltip>
  )
}

function EntryTools({
  index,
  last,
  onMove,
  onRemove,
}: {
  index: number
  last: number
  onMove: (to: number) => void
  onRemove: () => void
}) {
  return (
    <span className="flex items-center">
      <IconButton
        label="Move up"
        disabled={index === 0}
        onClick={() => onMove(index - 1)}
      >
        <ArrowUp className="h-3.5 w-3.5" />
      </IconButton>
      <IconButton
        label="Move down"
        disabled={index === last}
        onClick={() => onMove(index + 1)}
      >
        <ArrowDown className="h-3.5 w-3.5" />
      </IconButton>
      <IconButton label="Remove" onClick={onRemove}>
        <Trash2 className="h-3.5 w-3.5" />
      </IconButton>
    </span>
  )
}

/** An entry or setting the forms can't show: kept as it is, edited in YAML. */
function ReadOnly({
  title,
  value,
  errors,
  tools,
}: {
  title: string
  value: unknown
  errors?: string[]
  tools?: React.ReactNode
}) {
  return (
    <div className="grid gap-1.5 rounded-md border border-dashed p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-[12px] whitespace-nowrap">
          <span className="font-mono">{title}</span>
          <Badge variant="secondary">Edit in YAML</Badge>
        </span>
        {tools}
      </div>
      <pre className="overflow-x-auto font-mono text-[11px] text-muted-foreground">
        {JSON.stringify(value)}
      </pre>
      <ErrorLines lines={errors} />
    </div>
  )
}

function ParameterRow({
  name,
  spec,
  kinds,
  errors,
  onRename,
  onChange,
  onRemove,
}: {
  name: string
  spec: Spec
  kinds: BlueprintKinds
  errors?: string[]
  onRename: (to: string) => void
  onChange: (s: Spec) => void
  onRemove: () => void
}) {
  const type = String(spec.type)
  const set = (k: string, v: unknown) => onChange(setKey(spec, k, v))
  const extra = kinds.parameter_keys[type] ?? []
  return (
    <div className="grid gap-2 rounded-md border p-3">
      <div className="grid grid-cols-[minmax(5rem,1fr)_minmax(6rem,8rem)_minmax(7rem,2fr)_minmax(5rem,1fr)_auto_auto] items-end gap-2 max-md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <FormText
          label="Name"
          mono
          value={name}
          onChange={(v) => {
            const to = v.toLowerCase().replace(/[^a-z0-9_]/g, "_")
            if (to && to !== name) onRename(to)
          }}
        />
        <FormSelect
          label="Type"
          value={type}
          onChange={(v) => {
            if (!v) return
            // Keep what every type shares; drop the old type's own keys.
            const keep: Spec = { type: v }
            for (const k of kinds.parameter_common)
              if (
                k !== "type" &&
                k in spec &&
                !(k === "default" && (v === "object" || v !== type))
              )
                keep[k] = spec[k]
            if (v === "object") keep.object = Object.keys(kinds.object_types)[0]
            if (v === "choice") keep.choices = ["a", "b"]
            onChange(keep)
          }}
          options={kinds.parameter_types.map((t) => ({
            value: t,
            label: TYPE_LABEL[t] ?? t,
          }))}
        />
        <FormText
          label="Label"
          value={toText(spec.label)}
          onChange={(v) => set("label", v || undefined)}
        />
        {type === "object" ? (
          <FormSelect
            label="Picks"
            value={toText(spec.object) || null}
            onChange={(v) => set("object", v ?? undefined)}
            options={Object.entries(kinds.object_types).map(([v, l]) => ({
              value: v,
              label: l,
            }))}
          />
        ) : type === "boolean" ? (
          <FormSelect
            label="Default"
            value={spec.default === true ? "true" : "false"}
            onChange={(v) => set("default", v === "true" ? true : undefined)}
            options={[
              { value: "false", label: "No" },
              { value: "true", label: "Yes" },
            ]}
          />
        ) : type === "choice" ? (
          <FormSelect
            label="Default"
            value={toText(spec.default) || null}
            noneLabel="None"
            onChange={(v) => set("default", v ?? undefined)}
            options={(Array.isArray(spec.choices) ? spec.choices : []).map(
              (c) => ({ value: String(c), label: String(c) })
            )}
          />
        ) : (
          <FormText
            label="Default"
            mono
            value={toText(spec.default)}
            placeholder={
              type === "prefix"
                ? "10.0.0.0/24"
                : type === "ip"
                  ? "10.0.0.1/24"
                  : undefined
            }
            onChange={(v) =>
              set("default", fromText(type === "integer" ? "int" : "str", v))
            }
          />
        )}
        <FormCheckbox
          className="mb-2 whitespace-nowrap"
          label="Required"
          checked={spec.required === true}
          disabled={type === "object"}
          onChange={(v) => set("required", v || undefined)}
        />
        <IconButton label="Remove setting" onClick={onRemove}>
          <Trash2 className="h-3.5 w-3.5" />
        </IconButton>
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-2">
        <FormText
          label="Help"
          className="col-span-2"
          value={toText(spec.help)}
          placeholder="Shown under the setting"
          info="{{ name }} fills in another setting as it is typed."
          onChange={(v) => set("help", v || undefined)}
        />
        {extra
          .filter((k) => k !== "object")
          .map((k) =>
            k === "choices" ? (
              <FormText
                key={k}
                label="Choices"
                className="col-span-2"
                placeholder="small, large"
                value={
                  Array.isArray(spec.choices) ? spec.choices.join(", ") : ""
                }
                onChange={(v) =>
                  set(
                    "choices",
                    v
                      .split(",")
                      .map((c) => c.trim())
                      .filter(Boolean)
                  )
                }
              />
            ) : (
              <FormText
                key={k}
                label={label(k)}
                mono
                value={toText(spec[k])}
                onChange={(v) =>
                  set(k, fromText(k === "pattern" ? "str" : "int", v))
                }
              />
            )
          )}
      </div>
      <ErrorLines lines={errors} />
    </div>
  )
}

function EntryCard({
  index,
  kind,
  spec,
  kinds,
  refs,
  paramsOf,
  errors,
  warnings,
  tools,
  onChange,
}: {
  index: number
  kind: string
  spec: Spec
  kinds: BlueprintKinds
  refs: Record<string, string[] | undefined>
  paramsOf: (pred: (s: Spec) => boolean) => string[]
  errors?: string[]
  warnings?: string[]
  tools: React.ReactNode
  onChange: (s: Spec) => void
}) {
  const def = kinds.kinds[kind]
  const required = new Set(def.required)
  const set = (k: string, v: unknown) => onChange(setKey(spec, k, v))
  const ph = (names: string[]) => names.map((n) => `{{ ${n} }}`)
  const intParams = ph(paramsOf((s) => s.type === "integer"))
  const flags = paramsOf((s) => s.type === "boolean")

  const field = (key: string, ftype: string) => {
    const value = spec[key]
    const info = FIELD_INFO[`${kind}.${key}`]
    if (ftype.startsWith("ref:")) {
      // The object types are called after the model: floor_plan, floorplan.
      const of = ftype.slice(4)
      const picked = paramsOf(
        (s) => s.type === "object" && s.object === of.replace("_", "")
      )
      return (
        <FormText
          key={key}
          label={label(key)}
          mono
          required={required.has(key)}
          value={toText(value)}
          info={info}
          suggestions={[...(refs[of] ?? []), ...ph(picked)]}
          onChange={(v) => set(key, fromText("str", v))}
        />
      )
    }
    const sub = SUB_KEYS[ftype] as string[] | undefined
    if (sub) {
      const m = (value ?? {}) as Spec
      const setSub = (k: string, v: unknown) => {
        const next = setKey(m, k, v)
        set(key, Object.keys(next).length ? next : undefined)
      }
      return (
        <div
          key={key}
          className="col-span-full grid grid-cols-3 gap-2 max-md:grid-cols-[minmax(0,1fr)]"
        >
          <FormText
            label={`${label(key)} device`}
            mono
            required={required.has(key)}
            value={toText(m.device)}
            suggestions={refs.device ?? []}
            onChange={(v) => setSub("device", fromText("str", v))}
          />
          <FormText
            label={ftype === "end" ? `${label(key)} port` : "Interface"}
            mono
            required={required.has(key)}
            value={toText(ftype === "end" ? m.port : m.name)}
            onChange={(v) =>
              setSub(ftype === "end" ? "port" : "name", fromText("str", v))
            }
          />
          {ftype === "end" && (
            <FormSelect
              label={`${label(key)} kind`}
              value={toText(m.kind) || "interface"}
              onChange={(v) =>
                setSub("kind", v && v !== "interface" ? v : undefined)
              }
              options={kinds.port_kinds.map((p) => ({
                value: p,
                label: label(p),
              }))}
            />
          )}
        </div>
      )
    }
    if (ftype === "bool") {
      const opts = [
        { value: "true", label: "Yes" },
        { value: "false", label: "No" },
        ...ph(flags).map((p) => ({ value: p, label: p })),
      ]
      const cur =
        value === true ? "true" : value === false ? "false" : toText(value)
      if (cur && !opts.some((o) => o.value === cur))
        opts.push({ value: cur, label: cur })
      return (
        <FormSelect
          key={key}
          label={label(key)}
          value={cur || null}
          noneLabel="Not set"
          onChange={(v) =>
            set(
              key,
              v === "true" ? true : v === "false" ? false : (v ?? undefined)
            )
          }
          options={opts}
        />
      )
    }
    if (ftype.startsWith("one:")) {
      const opts = [
        ...ftype
          .slice(4)
          .split(",")
          .map((w) => ({ value: w, label: label(w) })),
        ...ph(paramsOf((s) => s.type === "choice")).map((p) => ({
          value: p,
          label: p,
        })),
      ]
      const cur = toText(value)
      if (cur && !opts.some((o) => o.value === cur))
        opts.push({ value: cur, label: cur })
      return (
        <FormSelect
          key={key}
          label={label(key)}
          value={cur || null}
          noneLabel="Not set"
          onChange={(v) => set(key, v ?? undefined)}
          options={opts}
        />
      )
    }
    const catalog = ftype.startsWith("catalog:") ? ftype.slice(8) : null
    const suggestions = catalog
      ? ph(paramsOf((s) => s.type === "object" && s.object === catalog))
      : ftype === "int" || ftype === "num"
        ? [...intParams, "{{ index }}"]
        : []
    return (
      <FormText
        key={key}
        label={label(key)}
        mono={key !== "description"}
        required={required.has(key)}
        value={toText(value)}
        suggestions={suggestions}
        info={info}
        placeholder={
          catalog === "traytype"
            ? "name"
            : catalog
              ? "slug"
              : ftype === "points"
                ? "2,4; 10,4"
                : undefined
        }
        onChange={(v) => set(key, fromText(ftype, v))}
      />
    )
  }

  const whenOpts = flags.flatMap((f) => [
    { value: `{{ ${f} }}`, label: `When ${f}` },
    { value: `{{ not ${f} }}`, label: `Unless ${f}` },
  ])
  const when = toText(spec.when)
  if (when && !whenOpts.some((o) => o.value === when))
    whenOpts.push({ value: when, label: when })

  return (
    <div className="grid gap-2 rounded-md border p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-sm whitespace-nowrap">
          <span className="font-medium">{KIND_ONE[kind] ?? label(kind)}</span>
          <span className="text-[11px] text-muted-foreground">
            #{index + 1}
          </span>
        </span>
        {tools}
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-2">
        <FormText
          label="Ref"
          mono
          value={toText(spec.ref)}
          info="Names this entry so later ones can point at it."
          onChange={(v) => set("ref", fromText("str", v))}
        />
        {Object.entries(def.fields).map(([k, t]) => field(k, t))}
        <FormText
          label="Count"
          mono
          value={toText(spec.count)}
          info="Makes this many; {{ index }} counts from 1."
          suggestions={intParams}
          onChange={(v) => set("count", fromText("int", v))}
        />
        <FormSelect
          label="When"
          value={when || null}
          noneLabel="Always"
          disabled={whenOpts.length === 0}
          onChange={(v) => set("when", v ?? undefined)}
          options={whenOpts}
        />
      </div>
      <ErrorLines lines={errors} />
      <ErrorLines lines={warnings} warning />
    </div>
  )
}
