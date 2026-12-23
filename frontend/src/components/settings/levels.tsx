import { createContext, useContext, useEffect, useRef, useState } from "react"
import type { ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useSearch } from "@tanstack/react-router"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { DeploymentSettings, TenantSettings } from "@/lib/api"
import { cardAnchor } from "@/lib/card-anchor"
import { SETTINGS_CARDS } from "@/lib/settings-catalog"
import { useMe } from "@/lib/use-me"
import { cn } from "@/lib/utils"
import { PageGate } from "@/components/change-sets/write-gate"
import { useFieldErrors } from "@/components/forms/use-field-errors"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SettingsCard } from "@/components/settings/settings-card"
import { useSettingsScopes } from "@/components/settings/use-settings-scopes"
import { Switch } from "@/components/ui/switch"

/**
 * Whom a setting is for: every tenant, this tenant, or one site.
 *
 * Every settings card says it in the same place, at the right of its header:
 * as a word where there is one level, as a choice where the reader holds more.
 * A card with levels is a `LevelCard`; it does the rest too: it opens on the
 * level that counts, says who does not follow a value for all tenants, and
 * lets a tenant or a site go back to the default.
 *
 * With one tenant nothing says whom it is for, and the card for "all tenants"
 * is the only one. A second tenant made later follows it, as the first does.
 * Only where that one tenant already has settings of its own do both show, as
 * there are two values then.
 */
export type Level = "deployment" | "tenant" | "site"

/** The settings page a card is on, by its catalog key; null outside Settings,
 * where a card says no level. */
export const SettingsPageContext = createContext<string | null>(null)

/** A choice of level shared by several cards (the LDAP server and what hangs
 * on it): each shows it, and changing one changes all. */
export const LevelContext = createContext<LevelChoiceProps | null>(null)

/** How a level is called. A tenant and a site go by their names. */
function useLevelNames(levels: readonly Level[] = []): (l: Level) => string {
  const { me } = useMe()
  // One tenant without settings of its own: only its sites can differ.
  const sites = me.one_tenant && !levels.includes("tenant")
  return (level) =>
    level === "deployment"
      ? sites
        ? "All sites"
        : "All tenants"
      : level === "tenant"
        ? (me.active_tenant?.name ?? "This tenant")
        : "This site"
}

export interface LevelChoiceProps {
  levels: readonly Level[]
  value: Level
  onChange: (level: Level) => void
  /** The picked site's name. */
  site?: string
  /** Drafts not saved, by level. */
  unsaved?: readonly Level[]
}

/** The choice of level in a card, widest first. */
export function LevelChoice({
  levels,
  value,
  onChange,
  site,
  unsaved = [],
}: LevelChoiceProps) {
  const name = useLevelNames(levels)
  return (
    <div
      role="radiogroup"
      aria-label="Settings for"
      className="flex max-w-full shrink-0 items-center gap-0.5 rounded-md bg-muted p-0.5"
    >
      {levels.map((level) => (
        <button
          key={level}
          type="button"
          role="radio"
          aria-checked={level === value}
          onClick={() => onChange(level)}
          className={cn(
            "max-w-40 truncate rounded px-2 py-0.5 text-xs whitespace-nowrap",
            level === value
              ? "bg-background font-medium text-foreground"
              : "text-muted-foreground hover:text-foreground"
          )}
        >
          {level === "site" && site ? site : name(level)}
          {unsaved.includes(level) && level !== value && " · Unsaved"}
        </button>
      ))}
    </div>
  )
}

/** The one level of a card that has no choice. Nothing with one tenant. */
export function LevelMark({ level, site }: { level: Level; site?: string }) {
  const { me } = useMe()
  const name = useLevelNames()
  if (me.one_tenant && level !== "site") return null
  return (
    <span className="shrink-0 pt-0.5 text-xs whitespace-nowrap text-muted-foreground">
      {level === "site" && site ? site : name(level)}
    </span>
  )
}

/** The level a card is for by the catalog, when it has just one. */
export function CatalogLevel({ title }: { title: string }) {
  const page = useContext(SettingsPageContext)
  const card = SETTINGS_CARDS.find(
    (c) => c.page === page && cardAnchor(c.label) === cardAnchor(title)
  )
  const levels = (card?.level ? [card.level] : (card?.scopes ?? [])).filter(
    (s) => s !== "user"
  )
  return levels.length === 1 ? <LevelMark level={levels[0]} /> : null
}

/** "Danbyte Demo has its own settings", "A, B and 2 more have their own". */
export function ownSettingsText(tenants: readonly string[]): string {
  if (tenants.length === 1) return `${tenants[0]} has its own settings.`
  const more = tenants.length - 3
  const names =
    more > 0
      ? `${tenants.slice(0, 3).join(", ")} and ${more} more`
      : `${tenants.slice(0, -1).join(", ")} and ${tenants.at(-1)}`
  return `${names} have their own settings.`
}

/** Groups a tenant can have settings of its own for (core.deployment
 * OWN_VALUES). */
export type OwnGroup =
  | "email"
  | "human_ids"
  | "device_fields"
  | "sharing"
  | "separation"
  | "datetime"
  | "digest"
  | "floorplan_popover"
  | "topology_card"

/** On the level for all tenants: which of them do not follow it. */
export function OwnSettings({ group }: { group: OwnGroup }) {
  const q = useQuery({
    queryKey: ["deployment-own-values"],
    queryFn: () =>
      api<Partial<Record<OwnGroup, string[]>>>("/api/deployment/own-values/"),
  })
  const tenants = q.data?.[group] ?? []
  return tenants.length ? (
    <Bar>
      <span>{ownSettingsText(tenants)}</span>
    </Bar>
  ) : null
}

const Bar = ({ children }: { children: ReactNode }) => (
  <div className="flex min-h-10 flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-border px-4 py-2 text-[13px]">
    {children}
  </div>
)

/** The first row of a tenant's or a site's level: its own settings, or the
 * default. Switching it off and saving is the way back to the default. */
export function OwnSwitch({
  level,
  own,
  onChange,
  label = "Own settings",
  off,
}: {
  level: Level
  own: boolean
  onChange: (own: boolean) => void
  label?: string
  /** What counts while it is off. */
  off?: string
}) {
  const { me } = useMe()
  return (
    <Bar>
      <label className="flex items-center gap-2 font-medium">
        <PageGate>
          <Switch checked={own} onCheckedChange={onChange} aria-label={label} />
        </PageGate>
        {label}
      </label>
      {!own && (
        <span className="text-xs text-muted-foreground">
          {off ??
            (level === "site"
              ? `Off uses the settings of ${me.active_tenant?.name ?? "the tenant"}.`
              : "Off uses the settings for all tenants.")}
        </span>
      )}
    </Bar>
  )
}

/** The level a link asked this card to open at (`?scope=tenant#mail-server`,
 * or `?scope=tenant` for the page). */
function useAskedLevel(title: string): Level | undefined {
  const search = useSearch({ strict: false }) as { scope?: unknown }
  const { scope } = search
  const hash =
    typeof window === "undefined" ? "" : window.location.hash.slice(1)
  if (hash && hash !== cardAnchor(title)) return undefined
  return scope === "deployment" || scope === "tenant" || scope === "site"
    ? scope
    : undefined
}

/**
 * Which level a card shows. `own` is whether this tenant has settings of its
 * own; undefined while that is not known yet.
 */
export function useCardLevel(
  title: string,
  has: readonly Level[],
  own: boolean | undefined
): { levels: Level[]; level: Level | undefined; setLevel: (l: Level) => void } {
  const held = useSettingsScopes()
  const { me } = useMe()
  const asked = useAskedLevel(title)
  const [picked, setPicked] = useState<Level | undefined>()
  // The same card, another link to it.
  const before = useRef(asked)
  useEffect(() => {
    if (asked !== before.current) setPicked(undefined)
    before.current = asked
  }, [asked])

  const mine = has.filter((l) => held[l])
  const single = has.length === 1
  const levels = mine.filter(
    (l) =>
      single ||
      !(l === "tenant" && me.one_tenant && own === false && held.deployment)
  )
  const counts =
    own === undefined && mine.includes("tenant")
      ? undefined
      : own && levels.includes("tenant")
        ? "tenant"
        : levels[0]
  const level = [picked, asked, counts].find((l) => l && levels.includes(l))
  return { levels, level, setLevel: setPicked }
}

/* ── the card ────────────────────────────────────────────────────────────── */

type Values = Record<string, unknown>

/** The settings of one level. */
export interface LevelStore<T extends Values> {
  /** What is stored at this level; undefined while it loads. */
  data: T | undefined
  error?: unknown
  /** Below "all tenants": whether what is stored counts, and what does
   * while it doesn't. */
  own?: boolean
  defaults?: T
  /** The only level there is: no default, and nothing to switch. */
  alone?: boolean
  /** Sends only what it is given. */
  save: (patch: Partial<T>, own?: boolean) => Promise<unknown>
}

export interface LevelForm<T> {
  level: Level
  value: T
  set: <TKey extends keyof T>(key: TKey, value: T[TKey]) => void
  patch: (values: Partial<T>) => void
  /** Written but never read back, such as a password. */
  secret: string
  setSecret: (value: string) => void
  errors: Record<string, string>
  /** The default is shown: nothing can be changed. */
  locked: boolean
  dirty: boolean
}

interface Draft<T> {
  own?: boolean
  values: Partial<T>
  secret: string
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

export function LevelCard<T extends Values>({
  title,
  description,
  badge,
  group,
  stores,
  secret,
  site,
  ownLabel,
  ownOff,
  layout,
  footer,
  children,
}: {
  title: string
  description?: ReactNode
  badge?: ReactNode
  group?: OwnGroup
  stores: Partial<Record<Level, LevelStore<T>>>
  /** The key of a write-only field. */
  secret?: string
  /** The site level's picked site, and the picker. */
  site?: { id?: string; name?: string; picker?: ReactNode }
  ownLabel?: string
  ownOff?: string
  layout?: "stack" | "rows" | "plain" | "flush"
  footer?: (form: LevelForm<T>) => ReactNode
  children: (form: LevelForm<T>) => ReactNode
}) {
  const qc = useQueryClient()
  const has = (["deployment", "tenant", "site"] as const).filter(
    (l) => stores[l]
  )
  const { levels, level, setLevel } = useCardLevel(
    title,
    has,
    stores.tenant && !stores.tenant.alone ? stores.tenant.own : false
  )
  const [drafts, setDrafts] = useState<Record<string, Draft<T> | undefined>>({})
  const [saving, setSaving] = useState(false)
  const { fieldErrors, handleApiError, reset } = useFieldErrors()

  const held = useSettingsScopes()
  if (!has.some((l) => held[l])) return null

  const store = level && stores[level]
  const failed = has.map((l) => held[l] && stores[l]?.error).find(Boolean)
  if (failed || !level || !store?.data)
    return (
      <SettingsCard title={title} description={description} badge={badge}>
        {failed ? <QueryError error={failed} /> : <Loading />}
      </SettingsCard>
    )

  const stored = store.data
  // Each site has a draft of its own.
  const at = (l: Level) => (l === "site" ? `site ${site?.id}` : l)
  const draftOf = (l: Level): Draft<T> =>
    drafts[at(l)] ?? { values: {}, secret: "" }
  const draft = draftOf(level)
  const below = level !== "deployment" && !store.alone
  const wasOwn = !below || !!store.own
  const own = !below || (draft.own ?? !!store.own)
  // Own settings start as what counted until now.
  const base = wasOwn ? stored : { ...stored, ...store.defaults }
  const value = own
    ? { ...base, ...draft.values }
    : { ...stored, ...store.defaults }
  const changed = Object.fromEntries(
    Object.entries(draft.values).filter(([k, v]) => !same(v, base[k]))
  ) as Partial<T>
  const dirty =
    own !== wasOwn ||
    (own && (Object.keys(changed).length > 0 || !!draft.secret))

  const edit = (next: Partial<Draft<T>>) =>
    setDrafts((d) => ({ ...d, [at(level)]: { ...draftOf(level), ...next } }))
  const patch = (values: Partial<T>) =>
    edit({ values: { ...draft.values, ...values } })

  const form: LevelForm<T> = {
    level,
    value,
    set: (key, v) => patch({ [key]: v } as unknown as Partial<T>),
    patch,
    secret: draft.secret,
    setSecret: (v) => edit({ secret: v }),
    errors: fieldErrors,
    locked: !own,
    dirty,
  }

  const save = async () => {
    // Going back to the default changes nothing else. New own settings are
    // sent whole: what is stored may be from long ago.
    const body = (
      !own
        ? {}
        : {
            ...(wasOwn ? changed : { ...store.defaults, ...changed }),
            ...(secret && draft.secret ? { [secret]: draft.secret } : {}),
          }
    ) as Partial<T>
    setSaving(true)
    try {
      await store.save(body, below && own !== wasOwn ? own : undefined)
      reset()
      setDrafts((d) => ({ ...d, [at(level)]: undefined }))
      void qc.invalidateQueries({ queryKey: ["deployment-own-values"] })
      toast.success("Saved")
    } catch (e) {
      const said = handleApiError(e)
      if (said) toast.error(said)
    } finally {
      setSaving(false)
    }
  }

  const choice = levels.length > 1 && (
    <LevelChoice
      levels={levels}
      value={level}
      onChange={(l) => {
        reset()
        setLevel(l)
      }}
      site={site?.name}
      unsaved={levels.filter((l) => {
        const d = draftOf(l)
        return d.own !== undefined || Object.keys(d.values).length > 0
      })}
    />
  )
  return (
    <SettingsCard
      title={title}
      description={description}
      badge={badge}
      layout={layout}
      aside={
        levels.length === 1 ? (
          <LevelMark level={level} site={site?.name} />
        ) : levels.length === 2 ? (
          choice
        ) : null
      }
      bar={
        <>
          {/* Three names do not fit beside a title. */}
          {levels.length > 2 && <Bar>{choice}</Bar>}
          {level === "site" && site?.picker && <Bar>{site.picker}</Bar>}
          {level === "deployment" && group && held.deployment && (
            <OwnSettings group={group} />
          )}
          {below && (
            <OwnSwitch
              level={level}
              own={own}
              label={ownLabel}
              off={ownOff}
              onChange={(v) => edit({ own: v })}
            />
          )}
        </>
      }
      onSave={() => void save()}
      dirty={dirty}
      saving={saving}
      footer={footer?.(form)}
      locked={!own}
    >
      {children(form)}
    </SettingsCard>
  )
}

/* ── where the settings are ──────────────────────────────────────────────── */

const DEPLOYMENT = "/api/deployment/email/"
const TENANT = "/api/tenant-settings/"

/** The tenant's settings, with the deployment's beside them. */
export function useTenantSettings(enabled = true) {
  return useQuery({
    queryKey: ["tenant-settings"],
    queryFn: () => api<TenantSettings>(TENANT),
    enabled,
  })
}

/** Everything a change of settings may show on. */
function useSettingsChanged() {
  const qc = useQueryClient()
  return () => {
    for (const key of ["me", "device-field-visibility"])
      void qc.invalidateQueries({ queryKey: [key] })
  }
}

/** Settings only a tenant has. */
export function useTenantOnly<T extends Values>(
  fields: readonly (keyof T & string)[]
): { tenant: LevelStore<T> } {
  const { tenant } = useMirrored<T>("", fields)
  return {
    tenant: { ...tenant, alone: true, own: undefined, defaults: undefined },
  }
}

const pick = (from: object, keys: readonly string[]): Values =>
  Object.fromEntries(keys.map((k) => [k, (from as Values)[k]]))

/** The two levels of a group that has the same field names on both
 * (core.effective_settings), and the tenant's switch for it. */
export function useMirrored<T extends Values>(
  own: string,
  fields: readonly (keyof T & string)[]
): { deployment: LevelStore<T>; tenant: LevelStore<T> } {
  const held = useSettingsScopes()
  const qc = useQueryClient()
  const changed = useSettingsChanged()
  const all = useQuery({
    queryKey: ["deployment-email"],
    queryFn: () => api<DeploymentSettings>(DEPLOYMENT),
    enabled: held.deployment,
  })
  const mine = useTenantSettings(held.tenant)
  return {
    deployment: {
      data: all.data && (pick(all.data, fields) as T),
      error: all.error,
      save: async (patch) => {
        const data = await api<DeploymentSettings>(DEPLOYMENT, {
          method: "PUT",
          body: JSON.stringify(patch),
        })
        qc.setQueryData(["deployment-email"], data)
        // It carries the defaults.
        void qc.invalidateQueries({ queryKey: ["tenant-settings"] })
        changed()
      },
    },
    tenant: {
      data: mine.data && (pick(mine.data, fields) as T),
      error: mine.error,
      own: mine.data && !!(mine.data as unknown as Values)[own],
      defaults: mine.data && (pick(mine.data.deployment_defaults, fields) as T),
      save: async (patch, on) => {
        const data = await api<TenantSettings>(TENANT, {
          method: "PUT",
          body: JSON.stringify({
            ...patch,
            ...(on === undefined ? {} : { [own]: on }),
          }),
        })
        qc.setQueryData(["tenant-settings"], data)
        changed()
      },
    },
  }
}
