import { useEffect, useMemo, useRef, useState } from "react"
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { toast } from "sonner"

import { api, ApiError } from "@/lib/api"
import { patchVersioned, useOpened } from "@/lib/edit-conflict"
import type {
  ComplianceCheck,
  ComplianceExpr,
  ComplianceField,
  CompliancePreview,
  ComplianceRule,
  ComplianceSeverity,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  asksHosts,
  saysNotInstalled,
  blankRule,
  fromTreeWithPaths,
  nodeForPath,
  toTree,
  treeId,
} from "@/lib/filter-expr"
import { useDebounced } from "@/lib/use-debounced"
import { useDraft } from "@/lib/use-rule-draft"
import type { FormDraft, NewTag } from "@/lib/use-form-fill"
import { useMe } from "@/lib/use-me"
import {
  CONFIG_KEYS,
  ConfigCheckFields,
  TryOnDevice,
  configFields,
} from "@/components/compliance/config-check"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { FormAssistant, Marked } from "@/components/assist/form-assistant"
import type { Expr, TreeGroup, TreeRule } from "@/lib/filter-expr"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import {
  Field,
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormFooter,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import type { SelectOption } from "@/components/forms"
import {
  ExpressionBuilder,
  MAX_GROUPS,
  RefPills,
} from "@/components/filter-expression"
import type { FieldSpec } from "@/components/filter-expression"
import {
  OBJECT_TYPE_LABEL,
  OneUserNote,
  PreviewNotes,
  countOf,
  invalidateCompliance,
} from "@/components/compliance/compliance-shared"
import { apiErrorToast } from "@/lib/api-toast"

const OBJECT_TYPES = Object.entries(OBJECT_TYPE_LABEL).map(
  ([value, label]) => ({
    value,
    label,
  })
)

// New rules are built from conditions; the three computed checks stay their
// own types and take the scope like any other.
const CHECKS: { value: ComplianceCheck; label: string }[] = [
  { value: "expression", label: "Conditions" },
  { value: "eol_status", label: "End-of-life status" },
  { value: "coverage", label: "Support coverage" },
  { value: "software_target", label: "Software target" },
  { value: "vulnerabilities", label: "Known vulnerabilities" },
  { value: "uplinks", label: "Uplinks" },
  { value: "power_feeds", label: "Power on two feeds" },
  { value: "single_point", label: "Single point of failure" },
  { value: "config", label: "Configuration" },
]
/** The checks on connections judge one type each; picking one sets it. */
const CHECK_TYPE: Partial<Record<ComplianceCheck, string>> = {
  uplinks: "device",
  power_feeds: "device",
  single_point: "site",
}
/** Checks that tell a host that passes from one nobody knows of. */
const KNOWS_PASSED = new Set<ComplianceCheck>([
  "expression",
  "required",
  "forbidden",
  "regex",
  "required_tag",
  "required_cf",
  "coverage",
  "uplinks",
  "power_feeds",
  "config",
])
const DEVICE_ROLES = {
  model: "devicerole",
  api: "/api/device-roles/",
  badge: "color" as const,
  noun: "device role",
}
// The single-field checks from before conditions: offered only on a rule
// that already uses one, with Convert to conditions.
const LEGACY_CHECKS: { value: ComplianceCheck; label: string }[] = [
  { value: "required", label: "Field must be set" },
  { value: "forbidden", label: "Field must be empty" },
  { value: "regex", label: "Field must match a pattern" },
  { value: "required_tag", label: "Must carry a tag" },
  { value: "required_cf", label: "Custom field must be set" },
]
const LEGACY = new Set(LEGACY_CHECKS.map((c) => c.value))

// An end-of-life, software target or known vulnerabilities check reads the
// platform and installs, so it suits devices and VMs; support coverage is a
// device's.
const PLATFORM_TYPES = new Set(["device", "virtualmachine"])
export const suits = (check: ComplianceCheck, types: string[]) =>
  CHECK_TYPE[check] !== undefined
    ? types.length === 1 && types[0] === CHECK_TYPE[check]
    : check === "eol_status" ||
        check === "software_target" ||
        check === "vulnerabilities" ||
        check === "config"
      ? types.every((t) => PLATFORM_TYPES.has(t))
      : check === "coverage"
        ? types.every((t) => t === "device")
        : true

const EOL_FAIL_ON: SelectOption[] = [
  { value: "eol", label: "End of life" },
  { value: "ending", label: "Support ending or ended" },
  { value: "unknown", label: "No end-of-life data" },
]
export const VULN_FAIL_ON: SelectOption[] = [
  { value: "kev", label: "In CISA KEV" },
  { value: "fix_first", label: "Fix first" },
  { value: "high", label: "High and above" },
  { value: "cvss", label: "CVSS at or over" },
]
const COVERAGE_FAIL_ON: SelectOption[] = [
  { value: "expired", label: "Expired or not covered" },
  { value: "expiring", label: "Expiring, expired or not covered" },
  { value: "lapsed", label: "Expired" },
]

// Compliance severity is a fixed scale rather than a catalog row, but it is
// rendered as a tinted pill wherever violations show up - the picker uses the
// same pill so the two never disagree.
const SEV_VARIANT: Record<
  ComplianceSeverity,
  "destructive" | "warning" | "secondary"
> = { critical: "destructive", warning: "warning", info: "secondary" }

export const SEVERITIES: SelectOption[] = (
  ["critical", "warning", "info"] as ComplianceSeverity[]
).map((s) => ({
  value: s,
  label: (
    <Badge variant={SEV_VARIANT[s]} className="capitalize">
      {s}
    </Badge>
  ),
}))

// A legacy `field` is a model attribute; a few are a different key in the
// condition fields.
const FIELD_ALIASES: Record<string, Record<string, string>> = {
  prefix: { cidr: "prefix" },
  ipaddress: { ip_address: "address", role: "ip_role" },
  vlan: { vlan_id: "vid", group: "vlan_group" },
  virtualmachine: { group: "vm_group", device: "host" },
}

/** What each check asks besides. */
const CHECK_KEYS = [
  "eol_fail_on",
  "include_software",
  "coverage_fail_on",
  "min_count",
  "uplink_roles",
  "count_members",
  "fail_on_unknown",
  "vuln_fail_on",
  "cvss_min",
  "vuln_version_only",
  ...CONFIG_KEYS,
].join(" ")
const FILL_LABELS: Record<string, string> = {
  name: "Name",
  severity: "Severity",
  description: "Description",
  enabled: "Enabled",
  blocks: "Block merging",
  remediation: "How to fix",
  object_types: "Object types",
  scope: "Only objects where",
  check_type: "Check",
  condition: "Must match",
  eol_fail_on: "Fails on",
  include_software: "Include installed software",
  coverage_fail_on: "Fails on",
  min_count: "At least",
  uplink_roles: "Role",
  count_members: "Count stack members",
  fail_on_unknown: "Fail without a version",
  vuln_fail_on: "Fails on",
  cvss_min: "CVSS",
  vuln_version_only: "Also possible ones",
  config_has: "Must have these lines",
  config_has_not: "Must not have these lines",
  config_block: "Blocks that start with",
  config_block_if: "Only blocks that have",
  config_regex: "Lines are patterns",
  fail_tag_ids: "Tags while this fails",
  pass_tag_ids: "Tags while this passes",
}

interface ExprError {
  path: string
  detail: string
}

/** The fields a rule on these types can name. */
export function useComplianceFields(types: string[]) {
  return useQuery({
    queryKey: ["compliance-fields", types.join(",")],
    queryFn: () =>
      api<{
        fields: ComplianceField[]
        /** What is missing to write a configuration check for these. */
        config_needs?: string
      }>(`/api/compliance/fields/?object_types=${types.join(",")}`),
    enabled: types.length > 0,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  })
}

const rootOf = (e: ComplianceExpr | null | undefined): TreeGroup =>
  toTree(e ?? null, MAX_GROUPS) ?? {
    kind: "group",
    id: treeId(),
    op: "and",
    items: [],
  }

function withRow(tree: TreeGroup): TreeGroup {
  return tree.items.length ? tree : { ...tree, items: [blankRule()] }
}

/** One more condition ANDed onto a tree. */
function andWith(tree: TreeGroup, rule: TreeRule): TreeGroup {
  const rows = tree.items.filter((i) => i.kind === "group" || i.field)
  if (tree.op === "and") return { ...tree, items: [...rows, rule] }
  return {
    kind: "group",
    id: treeId(),
    op: "and",
    items: rows.length ? [{ ...tree, items: rows }, rule] : [rule],
  }
}

function errorMap(tree: TreeGroup, errors: ExprError[] | undefined) {
  const out = new Map<number, string>()
  if (!errors?.length) return out
  const { paths } = fromTreeWithPaths(tree)
  for (const e of errors) {
    const id = nodeForPath(paths, e.path) ?? tree.id
    out.set(id, out.has(id) ? `${out.get(id)} ${e.detail}` : e.detail)
  }
  return out
}

export function ComplianceRuleForm({
  rule,
  draft,
  onSaved,
  onCancel,
}: {
  rule?: ComplianceRule
  /** Made in the chat, to go on with here. */
  draft?: FormDraft
  onSaved: () => void
  onCancel: () => void
}) {
  const qc = useQueryClient()
  const isEdit = !!rule
  const opened = useOpened(rule)
  const [name, setName] = useState(rule?.name ?? "")
  const [description, setDescription] = useState(rule?.description ?? "")
  const [remediation, setRemediation] = useState(rule?.remediation ?? "")
  const [types, setTypes] = useState<string[]>(
    rule?.object_types.length
      ? rule.object_types
      : rule
        ? [rule.object_type]
        : ["device"]
  )
  const [check, setCheck] = useState<ComplianceCheck>(
    rule?.check_type ?? "expression"
  )
  const [severity, setSeverity] = useState<ComplianceSeverity>(
    rule?.severity ?? "warning"
  )
  const [enabled, setEnabled] = useState(rule?.enabled ?? true)
  const [blocks, setBlocks] = useState(rule?.blocks ?? false)
  const [failTags, setFailTags] = useState<number[]>(
    rule?.fail_tags?.map((t) => t.id) ?? []
  )
  const [passTags, setPassTags] = useState<number[]>(
    rule?.pass_tags?.map((t) => t.id) ?? []
  )
  const [field, setField] = useState(rule?.field ?? "")
  const [pattern, setPattern] = useState(rule?.pattern ?? "")
  const [tag, setTag] = useState(rule?.tag ?? "")
  const [cfKey, setCfKey] = useState(rule?.cf_key ?? "")
  const [eolFailOn, setEolFailOn] = useState<string>(rule?.eol_fail_on || "eol")
  const [coverageFailOn, setCoverageFailOn] = useState<string>(
    rule?.coverage_fail_on || "expired"
  )
  const [includeSoftware, setIncludeSoftware] = useState(
    rule?.include_software ?? false
  )
  const [failOnUnknown, setFailOnUnknown] = useState(
    rule?.fail_on_unknown ?? false
  )
  const [vulnFailOn, setVulnFailOn] = useState<string>(
    rule?.vuln_fail_on || "kev"
  )
  const [cvssMin, setCvssMin] = useState<string>(
    rule?.cvss_min != null ? String(Number(rule.cvss_min)) : "9"
  )
  const [versionOnly, setVersionOnly] = useState(
    rule?.vuln_version_only ?? false
  )
  const [minCount, setMinCount] = useState(String(rule?.min_count ?? 2))
  const [uplinkRoles, setUplinkRoles] = useState<string[]>(
    rule?.uplink_roles ?? []
  )
  const [countMembers, setCountMembers] = useState(rule?.count_members ?? false)
  const [config, setConfig] = useState(() => configFields(rule))
  const {
    fieldErrors,
    handleApiError,
    reset: resetFieldErrors,
  } = useFieldErrors()
  const [scope, setScopeTree] = useState<TreeGroup>(() => rootOf(rule?.scope))
  const [condition, setConditionTree] = useState<TreeGroup>(() =>
    withRow(rootOf(rule?.condition))
  )
  const { canDo } = useMe()
  const [refs, setRefs] = useState(rule?.refs ?? {})
  const [marked, setMarked] = useState<string[]>([])
  const [errors, setErrors] = useState<{
    scope?: ExprError[]
    condition?: ExprError[]
  }>({})
  const setScope = (t: TreeGroup) => {
    setScopeTree(t)
    setErrors((e) => ({ ...e, scope: undefined }))
  }
  const setCondition = (t: TreeGroup) => {
    setConditionTree(t)
    setErrors((e) => ({ ...e, condition: undefined }))
  }

  const fieldsQ = useComplianceFields(types)
  const fields: FieldSpec[] = useMemo(
    () => (fieldsQ.data?.fields ?? []) as FieldSpec[],
    [fieldsQ.data]
  )

  // Tags by slug, for the legacy checks that name one.
  const wantsTags = (check === "coverage" && !!tag) || check === "required_tag"
  const tagsQ = useQuery({
    queryKey: ["expr-ref-options", "/api/tags/?picker=1"],
    queryFn: () =>
      apiAll<{ id: string; slug: string; name: string }>("/api/tags/?picker=1"),
    enabled: wantsTags,
    staleTime: 5 * 60_000,
  })
  const tagIdOf = (slug: string): string | null => {
    const hits = (tagsQ.data?.results ?? []).filter((t) => t.slug === slug)
    return hits.length === 1 ? String(hits[0].id) : null
  }

  // A coverage rule's "only with tag" is a scope condition now: moved over
  // once, when the slug names exactly one tag; the save then clears it.
  const movedTag = useRef(false)
  useEffect(() => {
    if (movedTag.current || check !== "coverage" || !tag || !tagsQ.data) return
    movedTag.current = true
    const id = tagIdOf(tag)
    if (!id) return
    setScopeTree((t) =>
      andWith(t, {
        kind: "rule",
        id: treeId(),
        field: "tags",
        cmp: "in",
        value: "",
        values: [id],
      })
    )
    setTag("")
  }, [tagsQ.data, check, tag])

  const scopeTree = check === "config" ? withoutEmptyPlatform(scope) : scope
  const scopeExpr = fromTreeWithPaths(scopeTree).expr
  const conditionExpr = fromTreeWithPaths(condition).expr

  const body = {
    name: name.trim(),
    description,
    remediation,
    object_types: types,
    scope: scopeExpr,
    condition: check === "expression" ? conditionExpr : null,
    check_type: check,
    severity,
    enabled,
    blocks: check !== "config" && blocks,
    fail_tag_ids: types.some((t) => PLATFORM_TYPES.has(t)) ? failTags : [],
    pass_tag_ids:
      types.some((t) => PLATFORM_TYPES.has(t)) && KNOWS_PASSED.has(check)
        ? passTags
        : [],
    field: LEGACY.has(check) ? field : "",
    pattern: check === "regex" ? pattern : "",
    tag: check === "required_tag" || check === "coverage" ? tag : "",
    cf_key: check === "required_cf" ? cfKey : "",
    eol_fail_on: check === "eol_status" ? eolFailOn : "",
    coverage_fail_on: check === "coverage" ? coverageFailOn : "",
    fail_on_unknown: check === "software_target" && failOnUnknown,
    include_software:
      check === "eol_status" && eolFailOn !== "unknown" && includeSoftware,
    ...vulnFields(check, vulnFailOn, cvssMin),
    vuln_version_only: check === "vulnerabilities" && versionOnly,
    min_count: check === "uplinks" ? Number(minCount) || null : null,
    uplink_roles: check === "uplinks" ? uplinkRoles : [],
    count_members: check === "uplinks" && countMembers,
    ...(check === "config" ? config : configFields()),
  }

  /** Puts what a draft changes in the form. What a rule has no value for keeps the
   * form's own start, such as the 9 of a CVSS score. */
  const fill = (d: Record<string, unknown>, more: FormDraft["refs"]) => {
    const text = (k: string, set: (v: string) => void) => {
      if (k in d) set(String(d[k] ?? ""))
    }
    const some = (k: string, set: (v: string) => void) => {
      if (d[k] !== undefined && d[k] !== null && d[k] !== "") set(String(d[k]))
    }
    const flag = (k: string, set: (v: boolean) => void) => {
      if (k in d) set(!!d[k])
    }
    const list = (k: string) => (d[k] ?? []) as (string | number)[]
    setRefs((was) => ({ ...was, ...more }))
    text("name", setName)
    text("description", setDescription)
    text("remediation", setRemediation)
    some("severity", (v) => setSeverity(v as ComplianceSeverity))
    flag("enabled", setEnabled)
    flag("blocks", setBlocks)
    if (list("object_types").length) setTypes(list("object_types").map(String))
    some("check_type", (v) => setCheck(v as ComplianceCheck))
    if ("scope" in d) setScope(rootOf(d.scope as ComplianceExpr | null))
    if ("condition" in d)
      setCondition(withRow(rootOf(d.condition as ComplianceExpr | null)))
    some("eol_fail_on", setEolFailOn)
    some("coverage_fail_on", setCoverageFailOn)
    flag("include_software", setIncludeSoftware)
    flag("fail_on_unknown", setFailOnUnknown)
    some("vuln_fail_on", setVulnFailOn)
    some("cvss_min", (v) => setCvssMin(String(Number(v))))
    flag("vuln_version_only", setVersionOnly)
    some("min_count", setMinCount)
    if ("uplink_roles" in d) setUplinkRoles(list("uplink_roles").map(String))
    flag("count_members", setCountMembers)
    if (CONFIG_KEYS.some((k) => k in d))
      setConfig((was) => ({
        ...was,
        ...Object.fromEntries(
          CONFIG_KEYS.filter((k) => k in d).map((k) => [
            k,
            k === "config_regex" ? !!d[k] : String(d[k] ?? ""),
          ])
        ),
      }))
    if ("fail_tag_ids" in d) setFailTags(list("fail_tag_ids").map(Number))
    if ("pass_tag_ids" in d) setPassTags(list("pass_tag_ids").map(Number))
  }
  const fillFrom = (d: Record<string, unknown>, more: FormDraft["refs"]) => {
    const before = { body, name, scope, condition }
    fill(d, more)
    return () => {
      fill(before.body, {})
      setName(before.name)
      // Also the rows that were not finished.
      setScope(before.scope)
      setCondition(before.condition)
    }
  }
  const addTag = (places: NewTag[], id: number) => {
    const failing = places.some((p) => p.field === "fail_tag_ids")
    const passing = places.some((p) => p.field === "pass_tag_ids")
    if (failing) setFailTags((was) => [...was, id])
    if (passing) setPassTags((was) => [...was, id])
    return () => {
      if (failing) setFailTags(failTags)
      if (passing) setPassTags(passTags)
    }
  }
  useDraft(draft, (d) => fill(d.body, d.refs))

  // Per type, the first in scope with a configuration: the preview knows it.
  const [first, setFirst] = useState<Record<string, string | undefined>>({})

  const save = useMutation({
    mutationFn: () =>
      isEdit
        ? patchVersioned(`/api/compliance-rules/${rule!.id}/`, body, opened)
        : api("/api/compliance-rules/", {
            method: "POST",
            body: JSON.stringify(body),
          }),
    onSuccess: () => {
      resetFieldErrors()
      qc.invalidateQueries({ queryKey: ["compliance-rules"] })
      qc.invalidateQueries({ queryKey: ["compliance-rule"] })
      invalidateCompliance(qc)
      toast.success(isEdit ? `Saved ${name.trim()}` : `Created ${name.trim()}`)
      onSaved()
    },
    onError: (err) => {
      const b =
        err instanceof ApiError && err.status === 400
          ? (err.body as Record<string, unknown>)
          : null
      const pathErrors = (v: unknown) =>
        Array.isArray(v) && v.every((x) => x && typeof x === "object")
          ? (v as ExprError[])
          : undefined
      const scopeErr = pathErrors(b?.scope)
      const condErr = pathErrors(b?.condition)
      if (scopeErr || condErr) {
        setErrors({ scope: scopeErr, condition: condErr })
        toast.error("Fix the marked conditions.")
        return
      }
      if (
        b &&
        [
          "vuln_fail_on",
          "cvss_min",
          "vuln_version_only",
          "min_count",
          "uplink_roles",
          "fail_tag_ids",
          "pass_tag_ids",
          "check_type",
          ...CONFIG_KEYS,
        ].some((k) => k in b)
      ) {
        const msg = handleApiError(err)
        if (msg) toast.error(msg)
        return
      }
      apiErrorToast(err)
    },
  })

  const legacyRule = LEGACY.has(check)
  // Shown, but not to be chosen without the right to read them all.
  const configNeeds = fieldsQ.data?.config_needs ?? ""
  const checkOptions = [
    ...CHECKS.filter((c) => CHECK_TYPE[c.value] || suits(c.value, types)).map(
      (c) =>
        c.value === "config" && configNeeds
          ? {
              value: c.value,
              disabled: true,
              label: (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <span className="pointer-events-auto">{c.label}</span>
                  </TooltipTrigger>
                  <TooltipContent side="right">{configNeeds}</TooltipContent>
                </Tooltip>
              ),
            }
          : c
    ),
    ...(legacyRule ? LEGACY_CHECKS.filter((c) => c.value === check) : []),
  ]

  const convert = () => {
    const keyOf = (f: string) => {
      if (fields.some((x) => x.key === f)) return f
      for (const t of types) {
        const alias = (
          FIELD_ALIASES[t] as Record<string, string> | undefined
        )?.[f]
        if (alias && fields.some((x) => x.key === alias)) return alias
      }
      return null
    }
    const row = (patch: Partial<TreeRule>): TreeRule => ({
      ...blankRule(),
      ...patch,
    })
    let tree: TreeGroup | null = null
    if (check === "required" || check === "forbidden" || check === "regex") {
      const key = keyOf(field)
      if (key && check === "regex")
        // The old check passed an empty value; so does this.
        tree = {
          kind: "group",
          id: treeId(),
          op: "or",
          items: [
            row({ field: key, cmp: "empty" }),
            row({ field: key, cmp: "matches", value: pattern }),
          ],
        }
      else if (key)
        tree = {
          kind: "group",
          id: treeId(),
          op: "and",
          items: [
            row({
              field: key,
              cmp: check === "required" ? "not_empty" : "empty",
            }),
          ],
        }
    } else if (check === "required_cf") {
      const key = keyOf(`cf.${cfKey}`)
      if (key)
        tree = {
          kind: "group",
          id: treeId(),
          op: "and",
          items: [row({ field: key, cmp: "not_empty" })],
        }
    } else if (check === "required_tag") {
      const id = tagIdOf(tag)
      if (id)
        tree = {
          kind: "group",
          id: treeId(),
          op: "and",
          items: [row({ field: "tags", cmp: "in", values: [id] })],
        }
    }
    if (!tree) {
      toast.error("This check has no condition to convert to.")
      return
    }
    setCondition(tree)
    setCheck("expression")
  }

  const toggleTypes = (next: string[]) => {
    if (!next.length) return
    // Keep the order picked: the first type is the rule's main one.
    const ordered = [
      ...types.filter((t) => next.includes(t)),
      ...next.filter((t) => !types.includes(t)),
    ]
    setTypes(ordered)
    if (!suits(check, ordered)) setCheck("expression")
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (name.trim()) save.mutate()
      }}
      className="@container grid gap-4"
    >
      <FormAssistant
        form="compliance-rule"
        id={rule?.id}
        allowed={canDo("compliancerule", isEdit ? "change" : "add")}
        placeholder="Gi1/0/1 must be up and in VLAN 10"
        values={body}
        labels={FILL_LABELS}
        fill={fillFrom}
        addTag={addTag}
        onMark={setMarked}
      />
      <FormColumns>
        <FormColumn>
          <FormSection title="Rule" card>
            <Marked fields="name" marked={marked}>
              <FormText
                label="Name"
                required
                autoFocus
                value={name}
                onChange={setName}
                placeholder="Servers need an owner"
              />
            </Marked>

            <Marked fields="severity" marked={marked}>
              <FormSelect
                label="Severity"
                value={severity}
                onChange={(v) =>
                  setSeverity((v as ComplianceSeverity) ?? "warning")
                }
                options={SEVERITIES}
              />
            </Marked>

            <Marked fields="description" marked={marked}>
              <FormTextarea
                label="Description"
                hint="Why this rule exists"
                value={description}
                onChange={setDescription}
                rows={3}
              />
            </Marked>

            <Marked fields="enabled" marked={marked}>
              <FormCheckbox
                label="Enabled"
                checked={enabled}
                onChange={setEnabled}
              />
            </Marked>

            <Marked fields="blocks" marked={marked}>
              {check !== "config" && (
                <FormCheckbox
                  label="Block merging"
                  info="A change set or planned change that would make an object newly fail this rule is not put live. What fails already never blocks, and neither does an ordinary save."
                  checked={blocks}
                  onChange={setBlocks}
                />
              )}
            </Marked>
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Remediation" card>
            <Marked fields="remediation" marked={marked}>
              <FormTextarea
                label="How to fix"
                hint="Markdown guide shown with this rule's violations - headings, lists, `code`, **bold**, links"
                value={remediation}
                onChange={setRemediation}
                rows={6}
                placeholder={"1. Open the device\n2. Set the missing field…"}
              />
            </Marked>{" "}
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormSection title="Applies to" card>
        <Marked fields="object_types" marked={marked}>
          <Field label="Object types" required group>
            <ToggleGroup
              type="multiple"
              variant="outline"
              size="sm"
              value={types}
              onValueChange={toggleTypes}
              className="flex-wrap"
              aria-label="Object types"
            >
              {OBJECT_TYPES.map((t) => (
                <ToggleGroupItem
                  key={t.value}
                  value={t.value}
                  className="px-3 whitespace-nowrap"
                >
                  {t.label}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </Field>
        </Marked>
        <Marked fields="scope" marked={marked}>
          <Field label="Only objects where" group>
            <ExpressionBuilder
              fields={fields}
              value={scope}
              onChange={setScope}
              types={types}
              errors={errorMap(scopeTree, errors.scope)}
              refs={refs}
              emptyText="Every object of the chosen types."
            />
          </Field>
        </Marked>
        {check === "config" && !namesPlatform(scopeExpr) && (
          <p className="text-[12px] text-muted-foreground">
            No platform chosen. The rule looks at every{" "}
            {types.map((t) => OBJECT_TYPE_LABEL[t].toLowerCase()).join(" and ")}
            .
          </p>
        )}
      </FormSection>

      <FormSection title="Check" card>
        <div className="grid gap-3 @md:grid-cols-2">
          <Marked fields="check_type" marked={marked}>
            <FormSelect
              label="Check"
              required
              value={check}
              onChange={(v) => {
                const next = (v as ComplianceCheck) ?? "expression"
                setCheck(next)
                const only = CHECK_TYPE[next]
                if (only && !suits(next, types)) setTypes([only])
                // Which devices need uplinks is nearly always a role.
                if (next === "uplinks" && scope.items.length === 0)
                  setScope(
                    andWith(scope, {
                      kind: "rule",
                      id: treeId(),
                      field: "role",
                      cmp: "in",
                      value: "",
                      values: [],
                    })
                  )
                // And the lines of a configuration go with a platform.
                if (next === "config" && scope.items.length === 0)
                  setScope(
                    andWith(scope, {
                      kind: "rule",
                      id: treeId(),
                      field: "platform",
                      cmp: "in",
                      value: "",
                      values: [],
                    })
                  )
              }}
              error={fieldErrors.check_type}
              options={checkOptions}
            />
          </Marked>
          {legacyRule && (
            <div className="flex items-end">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={convert}
              >
                Convert to conditions
              </Button>
            </div>
          )}
        </div>

        {check === "expression" && (
          <Marked fields="condition" marked={marked}>
            <Field label="Must match" required group>
              <ExpressionBuilder
                fields={fields}
                value={condition}
                onChange={setCondition}
                types={types}
                errors={errorMap(condition, errors.condition)}
                refs={refs}
              />
            </Field>
          </Marked>
        )}

        {legacyRule && check !== "required_tag" && check !== "required_cf" && (
          <FormText
            label="Field"
            required
            mono
            value={field}
            onChange={setField}
            placeholder="description"
          />
        )}
        {check === "regex" && (
          <FormText
            label="Pattern"
            required
            mono
            value={pattern}
            onChange={setPattern}
            placeholder="^[a-z0-9.-]+$"
            hint="Python regex"
          />
        )}
        {check === "required_tag" && (
          <FormText
            label="Tag slug"
            required
            mono
            value={tag}
            onChange={setTag}
            placeholder="monitored"
          />
        )}
        {check === "required_cf" && (
          <FormText
            label="Custom-field key"
            required
            mono
            value={cfKey}
            onChange={setCfKey}
            placeholder="owner"
          />
        )}
        <Marked
          fields={CHECK_KEYS}
          marked={marked}
          className="space-y-3 empty:hidden"
        >
          {check === "eol_status" && (
            <>
              <FormSelect
                label="Fails on"
                required
                value={eolFailOn}
                onChange={(v) => setEolFailOn(v ?? "eol")}
                options={EOL_FAIL_ON}
                hint="The platform's end-of-life status"
              />
              {eolFailOn !== "unknown" && (
                <FormCheckbox
                  label="Include installed software"
                  checked={includeSoftware}
                  onChange={setIncludeSoftware}
                />
              )}
            </>
          )}
          {check === "coverage" && (
            <FormSelect
              label="Fails on"
              required
              value={coverageFailOn}
              onChange={(v) => setCoverageFailOn(v ?? "expired")}
              options={COVERAGE_FAIL_ON}
              hint="The device's support and warranty coverage"
            />
          )}
          {check === "config" && (
            <ConfigCheckFields
              value={config}
              onChange={setConfig}
              errors={fieldErrors}
              disabled={!!configNeeds}
            />
          )}
          {check === "uplinks" && (
            <>
              <div className="grid gap-3 @md:grid-cols-[10rem_1fr]">
                <FormText
                  label="At least"
                  required
                  type="number"
                  min={1}
                  max={32}
                  step={1}
                  value={minCount}
                  onChange={setMinCount}
                  error={fieldErrors.min_count}
                />
                <Field
                  label="Different devices with role"
                  required
                  group
                  error={fieldErrors.uplink_roles}
                >
                  <RefPills
                    source={DEVICE_ROLES}
                    values={uplinkRoles}
                    onChange={setUplinkRoles}
                    refs={refs}
                  />
                </Field>
              </div>
              <FormCheckbox
                label="Count stack members separately"
                checked={countMembers}
                onChange={setCountMembers}
              />
            </>
          )}
          {check === "software_target" && (
            <FormCheckbox
              label="Fail without a version"
              checked={failOnUnknown}
              onChange={setFailOnUnknown}
            />
          )}
          {check === "vulnerabilities" && (
            <FormCheckbox
              label="Also possible ones"
              checked={versionOnly}
              onChange={setVersionOnly}
              info="Found by the version a program shows on its port. They may be fixed already."
            />
          )}
          {check === "vulnerabilities" && (
            <div className="grid gap-3 @md:grid-cols-2">
              <FormSelect
                label="Fails on"
                required
                value={vulnFailOn}
                onChange={(v) => setVulnFailOn(v ?? "kev")}
                options={VULN_FAIL_ON}
                hint="An open match no exception covers"
                error={fieldErrors.vuln_fail_on}
              />
              {vulnFailOn === "cvss" && (
                <FormText
                  label="CVSS"
                  required
                  type="number"
                  min={0.1}
                  max={10}
                  step={0.1}
                  value={cvssMin}
                  onChange={setCvssMin}
                  error={fieldErrors.cvss_min}
                />
              )}
            </div>
          )}
        </Marked>
        {check === "config" && !configNeeds && (
          <TryOnDevice
            body={ruleOnly(body)}
            types={types}
            first={first}
            onProblem={(e) => {
              const msg = handleApiError(e)
              if (msg) toast.error(msg)
            }}
          />
        )}
      </FormSection>

      {types.some((t) => PLATFORM_TYPES.has(t)) && (
        <FormSection title="Tags" card>
          <div className="grid gap-3 @md:grid-cols-2">
            {rule?.made_from ? (
              <Field label="While this fails, add">
                <p className="text-sm text-muted-foreground">
                  The tag of the rule{" "}
                  <Link
                    to="/tag-rules/$id"
                    params={{ id: rule.made_from.id }}
                    className="link"
                  >
                    {rule.made_from.name}
                  </Link>
                </p>
              </Field>
            ) : (
              <Marked fields="fail_tag_ids" marked={marked}>
                <FormTags
                  label="While this fails, add"
                  value={failTags}
                  onChange={setFailTags}
                  creatable
                  error={fieldErrors.fail_tag_ids}
                />
              </Marked>
            )}
            {KNOWS_PASSED.has(check) && (
              <Marked fields="pass_tag_ids" marked={marked}>
                <FormTags
                  label="While this passes, add"
                  value={passTags}
                  onChange={setPassTags}
                  creatable
                  error={fieldErrors.pass_tag_ids}
                />
              </Marked>
            )}
          </div>
          <p className="text-[12px] text-muted-foreground">
            {types.every((t) => PLATFORM_TYPES.has(t))
              ? "A host that is not checked doesn't count as passed."
              : "Only devices and virtual machines get tags. A host that is not checked doesn't count as passed."}
          </p>
        </FormSection>
      )}

      <PreviewStrip body={body} onFirst={setFirst} />

      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={isEdit ? "Save rule" : "Create rule"}
      />
    </form>
  )
}

/** The known vulnerabilities fields of a rule's body: blank for any other
 * check, and the CVSS score only when the check fails on one. */
export function vulnFields(
  check: ComplianceCheck,
  failOn: string,
  cvssMin: string
): { vuln_fail_on: string; cvss_min: number | null } {
  if (check !== "vulnerabilities") return { vuln_fail_on: "", cvss_min: null }
  const n = Number(cvssMin)
  return {
    vuln_fail_on: failOn,
    cvss_min:
      failOn === "cvss" && cvssMin.trim() !== "" && Number.isFinite(n)
        ? n
        : null,
  }
}

/** The rule without its name and tags, which change nothing it finds. */
const ruleOnly = (body: Record<string, unknown>) => ({
  ...body,
  name: undefined,
  fail_tag_ids: undefined,
  pass_tag_ids: undefined,
})

const hasLines = (body: Record<string, unknown>) =>
  !!String(body.config_has).trim() || !!String(body.config_has_not).trim()

/** The platform row that comes with the check asks nothing until it is filled in: the
 * form says that every device is meant, and the lines can be tried right away. */
export const withoutEmptyPlatform = (tree: TreeGroup): TreeGroup => ({
  ...tree,
  items: tree.items.filter(
    (i) =>
      !(
        i.kind === "rule" &&
        i.field === "platform" &&
        (i.cmp === "in" || i.cmp === "not_in") &&
        !i.values?.length
      )
  ),
})

/** Whether a scope says anything about the platform. */
export function namesPlatform(e: ComplianceExpr | null): boolean {
  if (!e) return false
  if (e.kind === "group") return e.terms.some(namesPlatform)
  return e.field.startsWith("platform")
}

/** What is wrong with the lines, from the server's answer. */
function configProblem(error: unknown): string | null {
  const b =
    error instanceof ApiError && error.status === 400
      ? (error.body as Record<string, unknown> | null)
      : null
  for (const k of ["check_type", ...CONFIG_KEYS]) {
    const v = b?.[k]
    if (Array.isArray(v) && typeof v[0] === "string") return v[0]
  }
  return null
}

/** "In scope 214 devices · 38 virtual machines - failing 12 · 3", refreshed
 * half a second after the rule stops changing, with a sample of the failing
 * objects per type. Counts only what you may view. Never blocks saving. */
function PreviewStrip({
  body,
  onFirst,
}: {
  body: Record<string, unknown>
  onFirst: (first: Record<string, string | undefined>) => void
}) {
  const key = JSON.stringify(ruleOnly(body))
  const debounced = useDebounced(key, 500)
  const [showSample, setShowSample] = useState(false)
  const ready =
    (body.object_types as string[]).length > 0 &&
    (body.check_type !== "expression" || body.condition !== null) &&
    (body.check_type !== "uplinks" ||
      (body.uplink_roles as string[]).length > 0) &&
    // Also what is asked, which runs half a second behind.
    (body.check_type !== "config" ||
      (hasLines(body) && hasLines(JSON.parse(debounced))))
  const q = useQuery({
    queryKey: ["compliance-preview", debounced],
    queryFn: () =>
      api<CompliancePreview>("/api/compliance-rules/preview/", {
        method: "POST",
        body: debounced,
      }),
    enabled: ready,
    retry: false,
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
  })
  const byType = Object.entries(q.data?.by_type ?? {})
  const config = body.check_type === "config"
  useEffect(() => {
    if (config && q.data)
      onFirst(
        Object.fromEntries(
          Object.entries(q.data.by_type).map(([t, r]) => [t, r.first?.id])
        )
      )
  }, [q.data, config, onFirst])

  return (
    <div
      className="rounded-lg border border-border bg-card px-4 py-3 text-[13px]"
      data-testid="rule-preview"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-[11px] font-semibold tracking-wide whitespace-nowrap uppercase">
          Preview
        </span>
        {!ready ? (
          <span className="text-muted-foreground">
            {body.check_type === "uplinks"
              ? "Pick a role."
              : config
                ? "Paste a line."
                : "Add a condition."}
          </span>
        ) : q.isError ? (
          <span className="text-muted-foreground">
            {(config && configProblem(q.error)) ||
              "Fix the rule to preview it."}
          </span>
        ) : q.data?.error ? (
          <Badge variant="destructive">{q.data.error}</Badge>
        ) : q.data ? (
          <>
            <span className="whitespace-nowrap">
              In scope{" "}
              {byType.map(([t, r]) => countOf(t, r.in_scope)).join(" · ")}
            </span>
            <span className="text-muted-foreground">-</span>
            <span className="whitespace-nowrap">
              {config
                ? `${byType
                    .map(([, r]) => (r.with_config ?? 0).toLocaleString())
                    .join(" · ")} have a configuration`
                : q.data.not_checked
                  ? `not checked: ${q.data.not_checked}`
                  : `failing ${byType
                      .map(([, r]) => r.failing.toLocaleString())
                      .join(" · ")}`}
            </span>
            {!config && byType.some(([, r]) => r.unknown) && (
              <span className="whitespace-nowrap text-muted-foreground">
                {asksHosts(body.condition as Expr | null) ||
                asksHosts(body.scope as Expr | null)
                  ? "not checked"
                  : "unknown"}{" "}
                {byType
                  .map(([, r]) => (r.unknown ?? 0).toLocaleString())
                  .join(" · ")}
              </span>
            )}
            {byType.some(([, r]) => r.sample.length) && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="ml-auto"
                onClick={() => setShowSample((s) => !s)}
              >
                {showSample ? "Hide sample" : "Sample"}
              </Button>
            )}
          </>
        ) : (
          <span className="text-muted-foreground">Counting…</span>
        )}
      </div>
      {(saysNotInstalled(body.condition as Expr | null) ||
        saysNotInstalled(body.scope as Expr | null)) && (
        <OneUserNote className="mt-2" />
      )}
      <PreviewNotes notes={byType.flatMap(([, r]) => r.notes ?? [])} />
      {showSample && q.data && !q.data.error && (
        <div className="mt-2 grid gap-3 @md:grid-cols-2">
          {byType
            .filter(([, r]) => r.sample.length)
            .map(([t, r]) => (
              <div key={t}>
                <div className="mb-1 text-[11px] text-muted-foreground">
                  {OBJECT_TYPE_LABEL[t] ?? t}
                </div>
                <ul className="space-y-0.5">
                  {r.sample.map((s) => (
                    <li key={s.id} className="flex gap-2">
                      <span className="truncate">{s.repr}</span>
                      {s.detail && (
                        <span className="truncate text-muted-foreground">
                          {s.detail}
                        </span>
                      )}
                      {s.site_name && (
                        <span className="text-muted-foreground">
                          {s.site_name}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
        </div>
      )}
    </div>
  )
}
