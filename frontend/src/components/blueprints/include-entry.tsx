import { useQuery } from "@tanstack/react-query"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  Blueprint,
  BlueprintCheck,
  BlueprintParameter,
  BlueprintVersion,
} from "@/lib/api"
import { FormSelect, FormText } from "@/components/forms"
import {
  BlueprintPicker,
  includableQuery,
} from "@/components/blueprints/blueprint-picker"
import type { BlueprintMini } from "@/components/blueprints/blueprint-picker"
import { fromText, setKey, toText } from "@/components/blueprints/builder-model"
import type { Spec } from "@/components/blueprints/builder-model"

// The Builder's Include entry (docs/features/blueprints.md#includes): which
// blueprint, which version, its settings filled in from this one's, and the
// name its objects go by here (`as`).

const LIST_KEY = ["blueprints-include-list"]

/** The included blueprint's parameters: its current ones, or a pinned
 * version's, read through the server check. */
function useChildParameters(id: string | undefined, version: number | null) {
  return useQuery({
    queryKey: ["blueprint-include-params", id, version],
    queryFn: async (): Promise<BlueprintParameter[]> => {
      if (version === null)
        return (await api<Blueprint>(`/api/blueprints/${id}/`)).parameters
      const v = await api<BlueprintVersion>(
        `/api/blueprints/${id}/versions/${version}/`
      )
      const found = await api<BlueprintCheck>("/api/blueprints/check/", {
        method: "POST",
        body: JSON.stringify({ body: v.body ?? "" }),
      })
      return found.parameters
    },
    enabled: !!id,
    staleTime: 60_000,
  })
}

export function IncludeCard({
  index,
  site,
  spec,
  paramsOf,
  errors,
  tools,
  onChange,
}: {
  index: number
  /** The including blueprint's own site; null when it is global. */
  site: string | null
  spec: Spec
  paramsOf: (pred: (s: Spec) => boolean) => string[]
  errors?: React.ReactNode
  tools: React.ReactNode
  onChange: (s: Spec) => void
}) {
  const set = (k: string, v: unknown) => onChange(setKey(spec, k, v))
  const slug = toText(spec.blueprint)
  const version = typeof spec.version === "number" ? spec.version : null
  const values = (spec.values ?? {}) as Record<string, unknown>

  const query = includableQuery(site)
  const list = useQuery({
    queryKey: [...LIST_KEY, query],
    queryFn: () => apiAll<BlueprintMini>(`/api/blueprints/?picker=1&${query}`),
    staleTime: 60_000,
  })
  const child = list.data?.results.find((b) => b.slug === slug)
  const versions = useQuery({
    queryKey: ["blueprint-versions", child?.id],
    queryFn: () =>
      api<BlueprintVersion[]>(`/api/blueprints/${child!.id}/versions/`),
    enabled: !!child,
    staleTime: 60_000,
  })
  const params = useChildParameters(child?.id, version)

  const ph = (names: string[]) => names.map((n) => `{{ ${n} }}`)
  const flags = paramsOf((s) => s.type === "boolean")
  const intParams = ph(paramsOf((s) => s.type === "integer"))
  const setValue = (name: string, v: unknown) => {
    const next = setKey(values, name, v)
    set("values", Object.keys(next).length ? next : undefined)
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
          <span className="font-medium">Include</span>
          <span className="text-[11px] text-muted-foreground">
            #{index + 1}
          </span>
        </span>
        {tools}
      </div>
      <div className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-2">
        <div className="col-span-2">
          <BlueprintPicker
            query={query}
            value={child?.id ?? null}
            required
            placeholder={slug || undefined}
            onChange={(id) => {
              const b = list.data?.results.find((x) => x.id === id)
              // Another blueprint: its own settings, its current version.
              onChange(
                setKey(
                  setKey(
                    setKey(spec, "blueprint", b ? b.slug : ""),
                    "values",
                    undefined
                  ),
                  "version",
                  undefined
                )
              )
            }}
          />
        </div>
        <FormSelect
          label="Version"
          value={version === null ? null : String(version)}
          noneLabel={child ? `Current (v${child.version})` : "Current"}
          disabled={!child}
          onChange={(v) => set("version", v ? Number(v) : undefined)}
          options={(versions.data ?? []).map((v) => ({
            value: String(v.version),
            label: `v${v.version}`,
          }))}
        />
        <FormText
          label="As"
          mono
          required
          value={toText(spec.as)}
          info="Its refs read as name.ref here, like closet1.sw1."
          onChange={(v) => set("as", fromText("str", v))}
        />
        <FormText
          label="Count"
          mono
          value={toText(spec.count)}
          info="Includes it this many times; {{ index }} counts from 1."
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
      {(params.data ?? []).length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-2 border-t pt-2">
          {(params.data ?? []).map((p) => (
            <ValueField
              key={p.name}
              p={p}
              value={values[p.name]}
              suggestions={ph(
                paramsOf((s) =>
                  p.type === "object"
                    ? s.type === "object" && s.object === p.object
                    : s.type !== "object"
                )
              )}
              onChange={(v) => setValue(p.name, v)}
            />
          ))}
        </div>
      )}
      {errors}
    </div>
  )
}

/** One of the included blueprint's settings. Empty takes its default. */
function ValueField({
  p,
  value,
  suggestions,
  onChange,
}: {
  p: BlueprintParameter
  value: unknown
  suggestions: string[]
  onChange: (v: unknown) => void
}) {
  const required = p.required || p.type === "object"
  if (p.type === "object" || p.type === "boolean" || p.type === "choice") {
    const opts =
      p.type === "boolean"
        ? [
            { value: "true", label: "Yes" },
            { value: "false", label: "No" },
          ]
        : p.type === "choice"
          ? (p.choices ?? []).map((c) => ({ value: c, label: c }))
          : []
    const all = [...opts, ...suggestions.map((s) => ({ value: s, label: s }))]
    const cur =
      value === true ? "true" : value === false ? "false" : toText(value)
    if (cur && !all.some((o) => o.value === cur))
      all.push({ value: cur, label: cur })
    return (
      <FormSelect
        label={p.label}
        required={required}
        value={cur || null}
        noneLabel={
          p.default !== null ? `Default (${String(p.default)})` : "Not set"
        }
        onChange={(v) =>
          onChange(
            v === "true" && p.type === "boolean"
              ? true
              : v === "false" && p.type === "boolean"
                ? false
                : (v ?? undefined)
          )
        }
        options={all}
      />
    )
  }
  return (
    <FormText
      label={p.label}
      mono
      required={required}
      value={toText(value)}
      placeholder={p.default !== null ? String(p.default) : undefined}
      suggestions={suggestions}
      onChange={(v) =>
        onChange(fromText(p.type === "integer" ? "int" : "str", v))
      }
    />
  )
}
