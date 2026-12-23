import { useEffect, useState } from "react"
import type { ReactNode } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { DeviceRole, TopologyCardSettings } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDeviceFieldVisibility } from "@/lib/list-fields"
import { useMe } from "@/lib/use-me"
import {
  LevelChoice,
  LevelMark,
  OwnSettings,
  OwnSwitch,
  useCardLevel,
} from "@/components/settings/levels"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { useUrlPatch, useUrlText } from "@/lib/use-url-state"
import { ColorBadge } from "@/components/cells/color-badge"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SegmentedTabs } from "@/components/segmented-tabs"
import {
  FieldListEditor,
  FieldScopeHeading,
  FieldScopeRow,
  useCustomFieldMeta,
} from "@/components/settings/field-list-editor"
import {
  SettingsCard,
  SettingsHeader,
} from "@/components/settings/settings-card"
import {
  cardLineOptions,
  hiddenCardLines,
} from "@/components/topology/diagram/card-lines"
import { Button } from "@/components/ui/button"
import { InfoTip } from "@/components/ui/info-tip"
import { Switch } from "@/components/ui/switch"

/**
 * Topology card lines: what a device card on the Diagram shows under its
 * name, for every device or per device role, at the tenant or deployment
 * tier. A saved view and a single device can still choose their own - those
 * are edited where they live, on the map and on the device.
 *
 * `?scope=tenant|deployment` picks the tier and `?role=<slug>` the role, so
 * the map can link straight to one role's lines.
 */
export const Route = createFileRoute("/settings/topology")({
  component: TopologySettingsPage,
})

const TIERS = ["tenant", "deployment"] as const
type Tier = (typeof TIERS)[number]

/** The scope key for every device; a role is `role:<slug>`. */
const GLOBAL = ""

const CF_MODELS = ["device"] as const

/** Which list a card uses, first hit wins - the same words as the device
 * form's Card lines. */
const CARD_LINE_ORDER = "Device, then view, then role, then All devices."

type Mode = "inherit" | "custom"

function TopologySettingsPage() {
  const { canManage, isLoading } = useMe()

  // `?scope=role:<slug>` is read as `?role=<slug>`, so a link written
  // either way lands on the role.
  const [rawScope] = useUrlText("scope")
  const patch = useUrlPatch()
  useEffect(() => {
    if (rawScope.startsWith("role:"))
      patch({ scope: undefined, role: rawScope.slice(5) }, { replace: true })
  }, [rawScope, patch])

  if (isLoading) return <Loading />
  if (!canManage)
    return (
      <p className="text-sm text-muted-foreground">
        Only administrators can open this page.
      </p>
    )

  return (
    <div className="space-y-6">
      <SettingsHeader
        title="Topology"
        badge={<InfoTip>{CARD_LINE_ORDER}</InfoTip>}
      >
        What a Diagram card shows
      </SettingsHeader>
      <CardLinesCard />
    </div>
  )
}

/** The lines of a device's card on the Diagram, for all tenants or this one. */
export function CardLinesCard() {
  const held = useSettingsScopes()
  const own = useQuery({
    queryKey: ["tenant-topology-card"],
    queryFn: () =>
      api<TopologyCardSettings>("/api/tenant-settings/topology-card/"),
    enabled: held.tenant,
  })
  const { levels, level, setLevel } = useCardLevel(
    "Card lines",
    ["deployment", "tenant"],
    held.tenant ? own.data?.override : false
  )
  if (own.isError) return <QueryError error={own.error} />
  if (!level || level === "site") return <Loading />
  // Keyed by level, so an unsaved edit never leaks into the other.
  return (
    <CardLines
      key={level}
      tier={level}
      aside={
        levels.length > 1 ? (
          <LevelChoice levels={levels} value={level} onChange={setLevel} />
        ) : (
          <LevelMark level={level} />
        )
      }
    />
  )
}

/** The editor's working copy of one tier. */
interface Draft {
  fields: string[]
  /** Nothing stored: the built-in default, which follows future releases. */
  isDefault: boolean
  roles: Record<string, string[]>
  /** Tenant tier: this tenant has its own lines. */
  override: boolean
}

const fromData = (d: TopologyCardSettings): Draft => ({
  fields: d.card_fields,
  isDefault: d.is_default,
  roles: d.role_overrides,
  override: d.override ?? false,
})

/** Key order carries no meaning in the role map. */
const sameDraft = (a: Draft, b: Draft) =>
  JSON.stringify(a.fields) === JSON.stringify(b.fields) &&
  a.isDefault === b.isDefault &&
  a.override === b.override &&
  JSON.stringify(Object.entries(a.roles).sort()) ===
    JSON.stringify(Object.entries(b.roles).sort())

function CardLines({ tier, aside }: { tier: Tier; aside: ReactNode }) {
  const qc = useQueryClient()
  const editingTenant = tier === "tenant"
  const queryKey = [
    editingTenant ? "tenant-topology-card" : "deployment-topology-card",
  ]
  const url = editingTenant
    ? "/api/tenant-settings/topology-card/"
    : "/api/deployment/topology-card/"

  const q = useQuery({
    queryKey,
    queryFn: () => api<TopologyCardSettings>(url),
  })
  const roles = useQuery({
    queryKey: ["device-roles"],
    queryFn: () => apiAll<DeviceRole>("/api/device-roles/"),
  })
  // Hidden custom fields never reach a card, so they are not offered.
  const cfMeta = useCustomFieldMeta(CF_MODELS, { skipHidden: true })
  const deviceFields = useDeviceFieldVisibility()

  const [role, setRole] = useUrlText("role", "", { replace: true })
  const [draft, setDraft] = useState<Draft | null>(null)
  // The list each scope had before "Name only", to put back when it goes off.
  const [stash, setStash] = useState<Record<string, string[]>>({})
  // A role's own list before it went back to Inherit, to put back on Custom.
  const [kept, setKept] = useState<Record<string, string[]>>({})

  /** What a save sends: the changed lists. Going back to the default leaves
   * the lines the tenant had; own lines are sent whole when they begin. */
  const changes = (d: Draft) => {
    const was = q.data && fromData(q.data)
    const starts = !!d.override && !was?.override
    return {
      ...(editingTenant && d.override !== was?.override
        ? { override: d.override }
        : {}),
      ...(editingTenant && !d.override
        ? {}
        : {
            ...(starts ||
            d.isDefault !== was?.isDefault ||
            JSON.stringify(d.fields) !== JSON.stringify(was.fields)
              ? { card_fields: d.isDefault ? null : d.fields }
              : {}),
            ...(starts || JSON.stringify(d.roles) !== JSON.stringify(was?.roles)
              ? { role_overrides: d.roles }
              : {}),
          }),
    }
  }

  const save = useMutation({
    mutationFn: (d: Draft) =>
      api<TopologyCardSettings>(url, {
        method: "PUT",
        body: JSON.stringify(changes(d)),
      }),
    onSuccess: (data) => {
      qc.setQueryData(queryKey, data)
      setDraft(null)
      // The Diagram and the device form read the effective lines.
      void qc.invalidateQueries({ queryKey: ["topology"] })
      void qc.invalidateQueries({ queryKey: ["topology-card"] })
      void qc.invalidateQueries({ queryKey: ["tenant-topology-card"] })
      void qc.invalidateQueries({ queryKey: ["deployment-own-values"] })
      toast.success("Saved")
    },
    onError: (e) => apiErrorToast(e),
  })

  if (q.isError) return <QueryError error={q.error} />
  if (!q.data) return <Loading />
  const data = q.data
  const saved = fromData(data)
  const mine = draft ?? saved
  // While the tenant follows the default, that is what is shown.
  const inheriting = editingTenant && !mine.override
  const cur: Draft =
    inheriting && data.deployment_defaults
      ? {
          fields: data.deployment_defaults.card_fields,
          isDefault: data.deployment_defaults.is_default,
          roles: data.deployment_defaults.role_overrides,
          override: false,
        }
      : mine
  const dirty =
    draft !== null &&
    (draft.override !== saved.override ||
      (!inheriting && !sameDraft(draft, saved)))
  const update = (next: Partial<Draft>) => setDraft({ ...cur, ...next })

  const roleList = roles.data?.results ?? []
  const roleBySlug = new Map(roleList.map((r) => [r.slug, r]))
  // Lists kept for a role that no longer exists: shown, so they can be
  // cleared, rather than riding along invisibly.
  const orphans = Object.keys(cur.roles).filter(
    (k) => !roleBySlug.has(k.slice(5))
  )

  const known =
    !role || !roles.data || roleBySlug.has(role) || `role:${role}` in cur.roles
  const scope = known && role ? `role:${role}` : GLOBAL
  const isGlobal = scope === GLOBAL

  // The picker the device form and the map's editors share.
  const { meta, groups, available } = cardLineOptions(
    data.available,
    cfMeta,
    hiddenCardLines(deviceFields)
  )

  const overriding = !inheriting && (isGlobal || scope in cur.roles)
  const current = isGlobal ? cur.fields : (cur.roles[scope] ?? cur.fields)
  const nameOnly = current.length === 0

  const setCurrent = (next: string[]) =>
    isGlobal
      ? update({ fields: next, isDefault: false })
      : update({ roles: { ...cur.roles, [scope]: next } })
  const setMode = (m: Mode) => {
    if (m === "custom") {
      if (!overriding)
        update({
          roles: { ...cur.roles, [scope]: kept[scope] ?? [...cur.fields] },
        })
      return
    }
    if (!(scope in cur.roles)) return
    const next = { ...cur.roles }
    setKept({ ...kept, [scope]: next[scope] })
    delete next[scope]
    update({ roles: next })
  }
  const setNameOnly = (on: boolean) => {
    if (on) {
      if (current.length) setStash({ ...stash, [scope]: current })
      setCurrent([])
      return
    }
    const fallback = !isGlobal && cur.fields.length ? cur.fields : data.defaults
    setCurrent(stash[scope] ?? fallback)
  }

  const scopeBadge = (key: string) => {
    const r = roleBySlug.get(key.slice(5))
    return (
      <ColorBadge
        name={r?.name ?? key.slice(5)}
        color={r?.color}
        className="max-w-full"
      />
    )
  }

  return (
    <SettingsCard
      title="Card lines"
      layout="flush"
      aside={aside}
      locked={inheriting}
      bar={
        editingTenant ? (
          <OwnSwitch
            level="tenant"
            own={cur.override}
            // Own lines start as what the tenant has until now.
            onChange={(override) =>
              setDraft(override ? { ...cur, override } : { ...saved, override })
            }
          />
        ) : (
          <OwnSettings group="topology_card" />
        )
      }
      onSave={() => save.mutate(cur)}
      dirty={dirty}
      saving={save.isPending}
      saveLabel="Save"
      footer={
        <>
          <Button
            variant="outline"
            size="sm"
            disabled={!dirty}
            onClick={() => {
              setDraft(null)
              setStash({})
              setKept({})
            }}
          >
            Discard
          </Button>
          {isGlobal && overriding && (
            <Button
              variant="ghost"
              size="sm"
              disabled={cur.isDefault}
              onClick={() => update({ fields: data.defaults, isDefault: true })}
            >
              Restore defaults
            </Button>
          )}
        </>
      }
    >
      <div className="flex">
        {/* A role without its own lines uses All devices, so only the roles
            that genuinely differ need configuring. */}
        <aside className="w-56 shrink-0 border-r border-border p-3">
          <FieldScopeHeading first>Applies to</FieldScopeHeading>
          <FieldScopeRow
            active={isGlobal}
            onSelect={() => setRole("")}
            label="All devices"
            custom={false}
          />

          {roleList.length + orphans.length > 0 && (
            <FieldScopeHeading>Device roles</FieldScopeHeading>
          )}
          {roleList.map((r) => (
            <FieldScopeRow
              key={r.id}
              active={scope === `role:${r.slug}`}
              onSelect={() => setRole(r.slug)}
              label={scopeBadge(`role:${r.slug}`)}
              custom={`role:${r.slug}` in cur.roles}
            />
          ))}
          {orphans.map((k) => (
            <FieldScopeRow
              key={k}
              active={scope === k}
              onSelect={() => setRole(k.slice(5))}
              label={scopeBadge(k)}
              custom
            />
          ))}
        </aside>

        <div className="min-w-0 flex-1 p-4">
          <h2 className="mb-3 text-sm font-semibold">
            {isGlobal ? "All devices" : scopeBadge(scope)}
          </h2>

          {/* A role inherits All devices or has its own list: the same
              Inherit / Custom the device form and the map's editors use. */}
          {!isGlobal && (
            <SegmentedTabs<Mode>
              className="mb-3"
              value={overriding ? "custom" : "inherit"}
              onValueChange={setMode}
              items={[
                { value: "inherit", label: "Inherit" },
                { value: "custom", label: "Custom" },
              ]}
            />
          )}

          {overriding ? (
            <div className="mb-3 flex items-center gap-3">
              <label className="flex items-center gap-2 text-[13px] whitespace-nowrap">
                <Switch
                  size="sm"
                  checked={nameOnly}
                  onCheckedChange={setNameOnly}
                  aria-label="Name only"
                />
                Name only
              </label>
              <span className="ml-auto text-[11px] whitespace-nowrap text-muted-foreground tabular-nums">
                {current.length} of {data.max_fields}
              </span>
            </div>
          ) : (
            <p className="mb-3 text-[11px] whitespace-nowrap text-muted-foreground">
              From All devices
            </p>
          )}

          <FieldListEditor
            value={current}
            onChange={setCurrent}
            editable={overriding}
            meta={meta}
            groups={groups}
            available={available}
            empty="The card shows just the device name."
            max={data.max_fields}
          />
        </div>
      </div>
    </SettingsCard>
  )
}
