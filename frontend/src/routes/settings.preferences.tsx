import {
  createFileRoute,
  useBlocker,
  useNavigate,
  useRouterState,
  useSearch,
} from "@tanstack/react-router"
import type { ShouldBlockFn } from "@tanstack/react-router"
import { Lock } from "lucide-react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { toast } from "sonner"

import { TABLES, type TableMeta } from "@/lib/tables"
import { api, type ColumnPrefSummary } from "@/lib/api"
import {
  PREFERENCE_TABS,
  isPreferenceTab,
  tabOfCard,
} from "@/lib/preference-tabs"
import type { PreferenceTab } from "@/lib/preference-tabs"
import { setFilterPanel } from "@/lib/filter-panel"
import { previewMenuLook, toSpacing, toStyle } from "@/lib/menu-look"
import { useUserPrefs } from "@/lib/use-user-prefs"
import { useTheme } from "@/components/theme-provider"
import { useLinkPrefs } from "@/components/link-prefs-provider"
import {
  FormCheckbox,
  FormColor,
  FormCombobox,
  FormSelect,
} from "@/components/forms"
import { LeaveGuardDialog } from "@/components/leave-guard-dialog"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { TwoFactorSection } from "@/components/two-factor-section"
import { MyLoginsCard } from "@/components/logins/my-logins-card"
import { PasswordSection } from "@/components/password-section"
import { ApiTokensSection } from "@/components/api-tokens-section"
import { SidebarCard } from "@/components/settings/sidebar-card"
import { PictureCard } from "@/components/settings/picture-card"
import { WorkingHoursCard } from "@/components/settings/working-hours-card"
import { WhatsNewPrefCard } from "@/components/settings/whats-new-cards"
import { GuidesCard } from "@/components/setup/guides-card"
import {
  SettingsCard,
  SettingsDirtyContext,
  SettingsGrid,
  SettingsHeader,
  cardAnchor,
} from "@/components/settings/settings-card"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { useTimezoneOptions } from "@/lib/use-timezones"
import { browserZone } from "@/lib/zones"
import { LABEL_LANGUAGE_OPTIONS } from "@/components/site-map/vector-style"

export const Route = createFileRoute("/settings/preferences")({
  validateSearch: (s: Record<string, unknown>): { tab?: PreferenceTab } =>
    isPreferenceTab(s.tab) ? { tab: s.tab } : {},
  component: PreferencesPage,
})

// One card per subject, each with its own Save (the site-settings shape),
// instead of one tall Display card that saved every control as it changed.
// A card's draft is only what you touched; Save sends those keys together.
function PreferencesPage() {
  // Unknown values still come through here, past the validation above.
  const asked = (useSearch({ strict: false }) as { tab?: unknown }).tab
  const hash = useRouterState({ select: (s) => s.location.hash })
  const navigate = useNavigate()
  // A link to a card opens the tab the card is under.
  const tab = tabOfCard(hash) ?? (isPreferenceTab(asked) ? asked : "profile")
  useEffect(() => {
    if (!tabOfCard(hash) || asked === tab) return
    void navigate({
      to: ".",
      search: (prev: Record<string, unknown>) => ({ ...prev, tab }),
      hash,
      replace: true,
    })
  }, [hash, asked, tab, navigate])
  useCardInView(hash)

  // A tab stays mounted once opened, so what was typed in it is still there;
  // its name says so.
  const [opened, setOpened] = useState<PreferenceTab[]>([tab])
  if (!opened.includes(tab)) setOpened([...opened, tab])
  const [unsaved, setUnsaved] = useState<string[]>([])
  const report = useCallback(
    (card: string, dirty: boolean) =>
      setUnsaved((was) =>
        was.includes(card) === dirty
          ? was
          : dirty
            ? [...was, card]
            : was.filter((c) => c !== card)
      ),
    []
  )
  const leaving = useLeaveGuard(unsaved.length > 0)

  const panels: Record<PreferenceTab, ReactNode> = {
    profile: (
      <SettingsGrid>
        <PictureCard />
        <WorkingHoursCard />
        <TaskEmailsCard />
      </SettingsGrid>
    ),
    display: (
      <SettingsGrid>
        <AppearanceCard />
        <TablesCard />
        <DatesCard />
        <SpaceMapCard />
        <SiteMapCard />
        <WhatsNewPrefCard />
        <GuidesCard />
      </SettingsGrid>
    ),
    // Both over the full width: the editor and its preview sit side by side.
    menu: (
      <>
        <NavigationCard />
        <SidebarCard />
      </>
    ),
    "sign-in": (
      <SettingsGrid>
        <PasswordSection />
        <TwoFactorSection />
        <MyLoginsCard />
        <ApiTokensSection />
      </SettingsGrid>
    ),
    tables: <TableLayoutsSection />,
  }

  return (
    <div data-settings-page className="space-y-6">
      <SettingsHeader title="Preferences">
        Your account - how Danbyte looks for you, your sign-in, and your keys.
        These apply to you only, not the whole tenant.
      </SettingsHeader>
      <SegmentedTabs<PreferenceTab>
        label="Preferences"
        value={tab}
        onValueChange={(v) =>
          void navigate({
            to: ".",
            search: (prev: Record<string, unknown>) => ({
              ...prev,
              tab: v === "profile" ? undefined : v,
            }),
          })
        }
        items={PREFERENCE_TABS.map((t) => ({
          ...t,
          count: unsaved.some((c) => tabOfCard(cardAnchor(c)) === t.value)
            ? "Unsaved"
            : null,
        }))}
      />
      <SettingsDirtyContext.Provider value={report}>
        {PREFERENCE_TABS.filter((t) => opened.includes(t.value)).map((t) => (
          <div key={t.value} hidden={t.value !== tab} className="space-y-6">
            {panels[t.value]}
          </div>
        ))}
      </SettingsDirtyContext.Provider>
      <LeaveGuardDialog
        blocker={leaving}
        description="Your preferences have unsaved changes."
      />
    </div>
  )
}

/** Holds a link away from the page while a card has unsaved changes. Another
 * tab is not away. */
function useLeaveGuard(dirty: boolean) {
  const ref = useRef(dirty)
  ref.current = dirty
  return useBlocker({
    shouldBlockFn: useCallback<ShouldBlockFn>(
      ({ current, next }) => ref.current && current.pathname !== next.pathname,
      []
    ),
    enableBeforeUnload: () => ref.current,
    withResolver: true,
  })
}

/** Keeps the card a link names in view while the cards around it load and
 * find their places, until somebody scrolls or clicks. */
function useCardInView(hash: string) {
  useEffect(() => {
    const card = hash ? document.getElementById(hash) : null
    if (!card || typeof ResizeObserver === "undefined") return
    const show = () => card.scrollIntoView({ block: "start" })
    const page = card.closest("[data-settings-page]")
    const ro = new ResizeObserver(show)
    if (page) ro.observe(page)
    show()
    const stop = () => {
      ro.disconnect()
      clearTimeout(timer)
      for (const e of EVENTS) window.removeEventListener(e, stop, true)
    }
    const timer = setTimeout(stop, 3000)
    for (const e of EVENTS) window.addEventListener(e, stop, true)
    return stop
  }, [hash])
}
const EVENTS = ["wheel", "pointerdown", "keydown", "touchstart"] as const

/** A card's unsaved edits over the server values: `get` reads the draft
 * first, `dirty` is true once a touched key differs, `save` sends the
 * touched keys in one request and clears the draft when it lands. */
function usePrefDraft() {
  const { values, setPrefs, saving } = useUserPrefs()
  const [draft, setDraft] = useState<Record<string, unknown>>({})
  const get = (key: string) => (key in draft ? draft[key] : values[key])
  const set = (key: string, value: unknown) =>
    setDraft((d) => ({ ...d, [key]: value }))
  const dirty = Object.keys(draft).some((k) => draft[k] !== values[k])
  const save = () => setPrefs(draft, () => setDraft({}))
  return { get, set, dirty, save, saving }
}

// The tenant default is the "auto" value for the date/time settings - see
// auth_api.user_prefs (user override → tenant default → deployment default).
const AUTO = "auto"

const DATE_FORMAT_OPTIONS = [
  { value: "YYYY-MM-DD", label: "2026-01-31 (ISO)" },
  { value: "DD.MM.YYYY", label: "31.01.2026" },
  { value: "DD/MM/YYYY", label: "31/01/2026" },
  { value: "MM/DD/YYYY", label: "01/31/2026" },
  { value: "DD MMM YYYY", label: "31 Jan 2026" },
]

// Theme and link styling live in the browser (providers, not server
// preferences) and apply as you pick them, so this card has no Save.
function AppearanceCard() {
  const { mode, setMode } = useTheme()
  const { linkIcons, setLinkIcons, linkColor, setLinkColor } = useLinkPrefs()
  return (
    <SettingsCard
      title="Appearance"
      description="Applies as you change it - this browser only."
    >
      <FormSelect
        label="Theme"
        value={mode}
        onChange={(v) => {
          if (v === "light" || v === "dark" || v === "system") setMode(v)
        }}
        options={[
          { value: "light", label: "Light" },
          { value: "dark", label: "Dark" },
          { value: "system", label: "System" },
        ]}
      />
      <FormCheckbox
        label="Show link icon on linked objects"
        hint="Adds a small chain glyph after links so clickable references stand out. Off keeps links as plain text that only underline on hover."
        checked={linkIcons}
        onChange={setLinkIcons}
      />
      <FormColor
        label="Link colour"
        hint="Colour used for links. Leave empty to keep them the same colour as text (underline on hover). Pick a hue if you want links to stand out - an accessibility aid."
        value={linkColor}
        onChange={setLinkColor}
      />
    </SettingsCard>
  )
}

function TablesCard() {
  const d = usePrefDraft()
  const { values } = useUserPrefs()
  const showFilters = d.get("show_filters") !== false
  const floating = d.get("float_filters") === true
  const filtersTouched = showFilters !== (values.show_filters !== false)
  return (
    <SettingsCard
      title="Tables"
      description="Rows, paging, shading and filters on every list."
      onSave={() => {
        // This tab may show the opposite: it follows the new choice from here.
        if (filtersTouched) setFilterPanel(null)
        d.save()
      }}
      dirty={d.dirty}
      saving={d.saving}
    >
      <FormSelect
        label="Table density"
        value={String(d.get("table_density") ?? "comfortable")}
        onChange={(v) => v && d.set("table_density", v)}
        options={[
          { value: "comfortable", label: "Comfortable" },
          { value: "compact", label: "Compact" },
        ]}
      />
      <FormSelect
        label="Default page size"
        value={String(d.get("page_size") ?? 25)}
        onChange={(v) => v && d.set("page_size", Number(v))}
        // The same list the API accepts (auth_api.user_prefs.PAGE_SIZE_CHOICES);
        // a value outside it fell through to a blank picker.
        options={[10, 25, 50, 100, 250, 500, 1000, 2000].map((n) => ({
          value: String(n),
          label: `${n} rows`,
        }))}
      />
      <FormCheckbox
        label="Striped table rows"
        checked={d.get("table_stripes") === true}
        onChange={(v) => d.set("table_stripes", v)}
      />
      <FormCheckbox
        label="Floating filters"
        info="The Filters button on a list, or Shift+F, opens the filters over the table instead of beside it, so the table keeps its full width."
        checked={floating}
        onChange={(v) => d.set("float_filters", v)}
      />
      <FormCheckbox
        label="Show filters by default"
        info="The Filters button on a list, or Shift+F, shows and hides them for all lists in that browser tab."
        checked={showFilters && !floating}
        disabled={floating}
        hint={floating ? "Not used while filters float" : undefined}
        onChange={(v) => d.set("show_filters", v)}
      />
    </SettingsCard>
  )
}

function DatesCard() {
  const d = usePrefDraft()
  const timezoneOptions = useTimezoneOptions()
  const timezone = String(d.get("timezone") ?? AUTO)
  const { settings } = useDateFormat()
  const autoZone = settings.one_timezone
    ? "The same as everybody"
    : `Your computer's (${browserZone()})`
  return (
    <SettingsCard
      title="Dates and times"
      description="Auto follows the tenant default."
      onSave={d.save}
      dirty={d.dirty}
      saving={d.saving}
    >
      <FormSelect
        label="Timestamps"
        hint="How dates show in tables - exact form is always on hover"
        value={String(d.get("time_format") ?? "relative")}
        onChange={(v) => v && d.set("time_format", v)}
        options={[
          { value: "relative", label: "Relative (3h ago)" },
          { value: "absolute", label: "Absolute (date & time)" },
        ]}
      />
      <FormSelect
        label="Date format"
        value={String(d.get("date_format") ?? AUTO)}
        onChange={(v) => v && d.set("date_format", v)}
        options={[
          { value: AUTO, label: "Auto (tenant default)" },
          ...DATE_FORMAT_OPTIONS,
        ]}
      />
      <FormSelect
        label="Clock"
        value={String(d.get("time_style") ?? AUTO)}
        onChange={(v) => v && d.set("time_style", v)}
        options={[
          { value: AUTO, label: "Auto (tenant default)" },
          { value: "24h", label: "24-hour (14:30)" },
          { value: "12h", label: "12-hour (2:30 PM)" },
        ]}
      />
      <FormCombobox
        label="Time zone"
        info="Pick one only to see times in another zone than your computer's."
        value={timezone === AUTO ? null : timezone}
        onChange={(v) => d.set("timezone", v ?? AUTO)}
        noneLabel={autoZone}
        placeholder={autoZone}
        searchPlaceholder="Search time zones…"
        options={timezoneOptions}
      />
    </SettingsCard>
  )
}

function NavigationCard() {
  const d = usePrefDraft()
  const style = d.get("menu_style")
  const spacing = d.get("menu_spacing")
  // The menu is beside the setting: it follows the pick, and goes back when
  // the page is left without saving.
  useEffect(() => {
    previewMenuLook({
      ...(style === undefined ? {} : { style: toStyle(style) }),
      ...(spacing === undefined ? {} : { spacing: toSpacing(spacing) }),
    })
    return () => previewMenuLook(null)
  }, [style, spacing])
  return (
    <SettingsCard
      title="Navigation"
      description="Where you land and how the menu looks."
      onSave={d.save}
      dirty={d.dirty}
      saving={d.saving}
    >
      <div className="grid gap-3 lg:grid-cols-3">
        <FormSelect
          label="Landing page"
          hint="Where Danbyte opens right after you log in"
          value={String(d.get("landing_page") ?? "/")}
          onChange={(v) => v && d.set("landing_page", v)}
          options={[
            { value: "/", label: "Dashboard" },
            { value: "/prefixes", label: "Prefixes" },
            { value: "/ips", label: "IP addresses" },
            { value: "/devices", label: "Devices" },
            { value: "/monitoring", label: "Monitoring" },
            { value: "/alerts", label: "Alerts" },
          ]}
        />
        <FormSelect
          label="Menu style"
          value={toStyle(style)}
          onChange={(v) => v && d.set("menu_style", v)}
          options={[
            { value: "standard", label: "Standard" },
            { value: "side", label: "Side panel" },
          ]}
        />
        <FormSelect
          label="Menu spacing"
          value={toSpacing(spacing)}
          onChange={(v) => v && d.set("menu_spacing", v)}
          options={[
            { value: "comfortable", label: "Comfortable" },
            { value: "compact", label: "Compact" },
          ]}
        />
      </div>
      <FormCheckbox
        label="One menu category open at a time"
        hint="Opening a category in the sidebar closes the others"
        checked={d.get("nav_one_open") === true}
        onChange={(v) => d.set("nav_one_open", v)}
      />
      <FormCheckbox
        label="Confirm before deleting"
        hint="Show a confirmation step on destructive actions"
        checked={d.get("confirm_destructive") !== false}
        onChange={(v) => d.set("confirm_destructive", v)}
      />
    </SettingsCard>
  )
}

function SiteMapCard() {
  const d = usePrefDraft()
  return (
    <SettingsCard
      title="Site map"
      description="Applies to vector basemaps."
      onSave={d.save}
      dirty={d.dirty}
      saving={d.saving}
    >
      <FormSelect
        label="Label language"
        value={String(d.get("map_label_language") ?? AUTO)}
        onChange={(v) => v && d.set("map_label_language", v)}
        options={[
          { value: AUTO, label: "Auto (deployment default)" },
          ...LABEL_LANGUAGE_OPTIONS,
        ]}
      />
    </SettingsCard>
  )
}

function SpaceMapCard() {
  const d = usePrefDraft()
  return (
    <SettingsCard
      title="Space map"
      description="The deepest subnet the prefix map draws, per family."
      onSave={d.save}
      dirty={d.dirty}
      saving={d.saving}
    >
      <FormSelect
        label="IPv4"
        value={String(d.get("space_map_v4_max") ?? 31)}
        onChange={(v) => v && d.set("space_map_v4_max", Number(v))}
        options={[
          { value: "24", label: "/24" },
          { value: "25", label: "/25" },
          { value: "26", label: "/26" },
          { value: "27", label: "/27" },
          { value: "28", label: "/28" },
          { value: "29", label: "/29" },
          { value: "30", label: "/30" },
          { value: "31", label: "/31 (full)" },
        ]}
      />
      <FormSelect
        label="IPv6"
        value={String(d.get("space_map_v6_max") ?? 128)}
        onChange={(v) => v && d.set("space_map_v6_max", Number(v))}
        options={[
          { value: "48", label: "/48" },
          { value: "52", label: "/52" },
          { value: "56", label: "/56" },
          { value: "60", label: "/60" },
          { value: "64", label: "/64" },
          { value: "96", label: "/96" },
          { value: "120", label: "/120" },
          { value: "128", label: "/128 (full)" },
        ]}
      />
    </SettingsCard>
  )
}

function TaskEmailsCard() {
  const d = usePrefDraft()
  const on = (key: string) => d.get(key) !== false
  return (
    <SettingsCard
      title="Task emails"
      description="Personal mails about tasks and deliveries - each kind can be switched off on its own."
      onSave={d.save}
      dirty={d.dirty}
      saving={d.saving}
    >
      <FormCheckbox
        label="Assigned to me"
        hint="Someone puts you on a task"
        checked={on("notify_task_assigned")}
        onChange={(v) => d.set("notify_task_assigned", v)}
      />
      <FormCheckbox
        label="My team's queue"
        hint="A task lands on one of your teams and nobody has claimed it"
        checked={on("notify_task_queue")}
        onChange={(v) => d.set("notify_task_queue", v)}
      />
      <FormCheckbox
        label="Comments"
        hint="A comment on a task you created, work on, or commented on"
        checked={on("notify_task_comments")}
        onChange={(v) => d.set("notify_task_comments", v)}
      />
      <FormCheckbox
        label="@mentions"
        hint="Someone @names you in a task comment"
        checked={on("notify_task_mentions")}
        onChange={(v) => d.set("notify_task_mentions", v)}
      />
      <FormCheckbox
        label="Daily work reminder"
        hint="Each morning: your overdue and upcoming tasks - only sent when you have some"
        checked={on("notify_task_due")}
        onChange={(v) => d.set("notify_task_due", v)}
      />
      <FormCheckbox
        label="Change sets"
        hint="One waits for your approval, or yours was approved or sent back"
        checked={on("notify_change_sets")}
        onChange={(v) => d.set("notify_change_sets", v)}
      />
      <FormSelect
        label="Changes at sites"
        info="A change at a site is approved, gets another time, is live or is called off. By mail and the bell."
        value={
          d.get("notify_site_changes") === true
            ? "all"
            : d.get("notify_site_changes") === false
              ? "never"
              : "mine"
        }
        onChange={(v) =>
          d.set("notify_site_changes", v === "mine" ? null : v === "all")
        }
        options={[
          { value: "mine", label: "At the sites I look after" },
          { value: "all", label: "At every site I can change" },
          { value: "never", label: "Never" },
        ]}
      />
      <FormCheckbox
        label="Deliveries"
        hint="Sent to, late at, or answered by a site you look after"
        checked={on("notify_deliveries")}
        onChange={(v) => d.set("notify_deliveries", v)}
      />
    </SettingsCard>
  )
}

// One bulk request for the whole table list (instead of N per-table fetches -
// Django's dev server is single-threaded, so the fan-out made this page crawl).
// Grouped by area with a filter, the same shape as the tenant's Table
// layouts page, so the two read as one thing seen from two sides.
function TableLayoutsSection() {
  const qc = useQueryClient()
  const [q, setQ] = useState("")
  const summary = useQuery({
    queryKey: ["col-prefs-bulk"],
    queryFn: () =>
      api<Record<string, ColumnPrefSummary>>("/api/prefs/columns/"),
    staleTime: 60_000,
  })

  const reset = useMutation({
    mutationFn: (tableId: string) =>
      api(`/api/prefs/columns/${tableId}/`, { method: "DELETE" }),
    onSuccess: (_d, tableId) => {
      qc.invalidateQueries({ queryKey: ["col-prefs-bulk"] })
      qc.invalidateQueries({ queryKey: ["col-pref", tableId] })
      toast.success("Reset to tenant default")
    },
    onError: (err) => apiErrorToast(err),
  })

  const groups = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const match = (t: TableMeta) =>
      !needle ||
      t.label.toLowerCase().includes(needle) ||
      t.area.toLowerCase().includes(needle)
    const byArea = new Map<string, TableMeta[]>()
    for (const t of TABLES.filter(match)) {
      const list = byArea.get(t.area) ?? []
      list.push(t)
      byArea.set(t.area, list)
    }
    return [...byArea.entries()].sort((a, b) => a[0].localeCompare(b[0]))
  }, [q])
  const total = groups.reduce((n, [, list]) => n + list.length, 0)

  return (
    <SettingsCard
      title="Table layouts"
      description={
        <>
          Reorder and show/hide columns from the{" "}
          <span className="font-medium">Columns</span> menu on each table. Your
          choices are saved per table - there's nothing to save here. Reset one
          to fall back to the tenant default.
        </>
      }
    >
      <div className="flex items-center gap-2">
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Filter tables…"
          className="h-8 max-w-xs"
        />
        <span className="text-[11px] text-muted-foreground">
          {total} of {TABLES.length}
        </span>
      </div>
      {groups.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing matches.</p>
      ) : (
        <div className="columns-[24rem] gap-4">
          {groups.map(([area, list]) => (
            <div key={area} className="mb-4">
              <h3 className="mb-1.5 break-after-avoid text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                {area}
              </h3>
              {/* A long area runs on in the next column. */}
              <div className="divide-y divide-border rounded-md border border-border box-decoration-clone">
                {list.map((t) => (
                  <TablePrefRow
                    key={t.id}
                    table={t}
                    summary={summary.data?.[t.id]}
                    onReset={() => reset.mutate(t.id)}
                    resetting={reset.isPending}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </SettingsCard>
  )
}

const SOURCE_LABEL: Record<string, string> = {
  user: "Customised",
  preset: "Preset",
  default: "Tenant default",
  tenant_forced: "Locked by admin",
  none: "Default",
}

function TablePrefRow({
  table,
  summary,
  onReset,
  resetting,
}: {
  table: TableMeta
  summary?: ColumnPrefSummary
  onReset: () => void
  resetting: boolean
}) {
  const source = summary?.source ?? "none"
  const isForced = summary?.is_forced ?? false
  const hasUserRow = summary?.has_user_row ?? false
  return (
    <div className="flex break-inside-avoid items-center gap-3 px-3 py-1.5 text-sm">
      <span className="min-w-0 flex-1 truncate">{table.label}</span>
      <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground">
        {isForced && <Lock className="h-3 w-3" />}
        {source === "preset" && summary?.preset
          ? `Preset: ${summary.preset.name}`
          : (SOURCE_LABEL[source] ?? "Default")}
      </span>
      <Button
        variant="ghost"
        size="sm"
        className="h-7 px-2 text-xs"
        disabled={!hasUserRow || isForced || resetting}
        onClick={onReset}
      >
        Reset
      </Button>
    </div>
  )
}
