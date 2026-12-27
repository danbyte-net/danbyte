import { nodeText, usePageTitle } from "@/lib/page-title"
import { type ReactNode } from "react"
import {
  Link,
  useNavigate,
  useSearch,
  type LinkProps,
} from "@tanstack/react-router"
import { CalendarClock, ChevronLeft, ChevronRight, House } from "lucide-react"

import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Tabs, TabsContent } from "@/components/ui/tabs"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { GroupedTabs } from "@/components/grouped-tabs"
import { useDetailIO } from "@/components/detail-actions"
import { ExportMenu, MoreMenu } from "@/components/action-ribbon"
import {
  DropdownMenuItem,
  DropdownMenuSeparator,
} from "@/components/ui/dropdown-menu"
import { useRegisterPresence } from "@/lib/presence-context"
import { usePlanFromObject } from "@/components/planning/plan-from-object"
import { ChangeSetMark } from "@/components/change-sets/change-set-mark"
import { ObjectSiteNote } from "@/components/object-site-note"
import {
  ProblemHeroBadge,
  ReportedProvider,
  useObjectProblems,
} from "@/components/problems/object-problems"
import {
  BEFORE_TAB,
  ProblemsBefore,
  useProblemsBefore,
} from "@/components/problems/problems-before"
import { PlannedChangeBadge } from "@/components/planning/planned-change-badge"
import { ObjectOverdueWarning } from "@/components/planning/object-tasks"
import { PartOfDeployment } from "@/components/blueprints/deployment-state"
import {
  ObjectPlanningPanel,
  useCanViewPlanning,
  useObjectPlannedCount,
} from "@/components/planning/object-planning"
import { objectForPath, pageObject } from "@/lib/object-routes"
import { useRouterState } from "@tanstack/react-router"
import { useDefaultTabPref } from "@/lib/use-url-tab"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// ─── The canonical detail-page chrome ────────────────────────────────────
//
// Every `/thing/<id>` page shares the same shell: a breadcrumb header bar
// (back link + name + the action ribbon), an optional hero
// strip (title + stats), and a SegmentedTabs strip over scrollable panes.
// DetailShell owns all of it so the ~40 detail routes can't drift on header
// height, tab-strip styling, pane padding, presence, or button order.
//
//   <DetailShell
//     backTo="/vlans" backLabel="VLANs"
//     title={<span className="font-mono">{v.vlan_id} · {v.name}</span>}
//     presence={{ type: "vlan", id: v.id }}
//     edit={canEdit && <EditButton to="/vlans/$id/edit" params={{ id }} />}
//     remove={canDelete && <DeleteButton onClick={() => setDeleting(v)} />}
//     hero={
//       <DetailHero
//         title={`VLAN ${v.vlan_id}`} mono
//         badges={<StatusBadge status={v.status} />}
//         tags={<TagList tags={v.tags} />}
//         description={v.description}
//         stats={<DetailStat label="Prefixes" value={v.prefix_count} />}
//       />
//     }
//     tabs={[{ value: "overview", label: "Overview" }, …]}
//     tab={tab} onTabChange={setTab}
//   >
//     <DetailTab value="overview"><VlanOverview/></DetailTab>
//     …
//   </DetailShell>

export interface DetailTabItem {
  value: string
  label: React.ReactNode
  count?: number
  /** What a scan found here and nobody accepted yet: "2 · 5 found". */
  found?: number
  /** A small mark after the label (a drift dot). */
  marker?: ReactNode
  /** The group whose menu holds this tab (#586), for a page with more tabs
   * than fit a row. Tabs that name none stay on the bar. A page where no tab
   * names a group has the plain strip. */
  group?: string
}

/** Route-derived planned-change pill: every object detail page announces open
 * planned changes in its header, with no per-page wiring. Renders nothing when
 * nothing is planned (or the route isn't an object page). */
function PlannedForRoute() {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const target = objectForPath(pathname)
  if (!target) return null
  return (
    <PlannedChangeBadge
      objectType={target.objectType}
      objectId={target.id}
      prominent
    />
  )
}

/** The tab value DetailShell adds on object pages. */
export const PLANNING_TAB = "planning"
/** The tab's earlier name: `?tab=tasks` links keep working. */
export const TASKS_TAB = "tasks"

export function withPlanningTab(
  tabs: DetailTabItem[],
  count: number | undefined
): DetailTabItem[] {
  return withTab(tabs, PLANNING_TAB, "Planning", count)
}

/** Insert a tab of the shell before Journal / Change log, which always stay
 * last, or at the end on a page that has neither. */
function withTab(
  tabs: DetailTabItem[],
  value: string,
  label: string,
  count: number | undefined
): DetailTabItem[] {
  if (tabs.some((t) => t.value === value)) return tabs
  const at = tabs.findIndex(
    (t) => t.value === "journal" || t.value === "history"
  )
  const item: DetailTabItem = {
    value,
    label,
    count,
    ...(tabs[at]?.group ? { group: tabs[at].group } : {}),
  }
  return at === -1
    ? [...tabs, item]
    : [...tabs.slice(0, at), item, ...tabs.slice(at)]
}

/** Route-derived planning for an object page: the Planning tab (open count
 * on the tab) and the assignee-only overdue warning. Owns `?tab=planning`
 * (and the old `?tab=tasks`) itself, so a page's own tab allow-list never has
 * to learn about it - any other tab click goes to the page's handler, which
 * rewrites `?tab=` as usual. */
function useObjectPlanning(
  tabs: DetailTabItem[],
  tab: string,
  onTabChange: (v: string) => void
) {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const search = useSearch({ strict: false })
  const navigate = useNavigate()
  const target = objectForPath(pathname)
  const canView = useCanViewPlanning()
  const count = useObjectPlannedCount(
    target?.objectType ?? "",
    target?.id ?? "",
    canView && !!target
  )
  if (!canView || !target) {
    return { target: null, tabs, tab, onTabChange }
  }
  const asked = search.tab === PLANNING_TAB || search.tab === TASKS_TAB
  return {
    target,
    tabs: withPlanningTab(tabs, count ? count : undefined),
    tab: asked ? PLANNING_TAB : tab,
    onTabChange: (v: string) => {
      if (v !== PLANNING_TAB) return onTabChange(v)
      void navigate({
        to: ".",
        search: (prev: Record<string, unknown>) => ({
          ...prev,
          tab: PLANNING_TAB,
        }),
      })
    },
  }
}

export function DetailShell({
  backTo,
  backParams,
  backSearch,
  backLabel,
  crumbs,
  title,
  presence,
  add,
  edit,
  actions,
  exports,
  more,
  remove,
  hero,
  tabs,
  tab,
  onTabChange,
  children,
}: {
  backTo: LinkProps["to"]
  /** Params/search for parameterised back targets (e.g. an interface going
   * back to its owning device's Components tab). */
  backParams?: LinkProps["params"]
  backSearch?: LinkProps["search"]
  backLabel: string
  /** Optional intermediate breadcrumb segment(s) between the back link and the
   * title - e.g. the parent prefix on an IP page. Rendered with a trailing
   * chevron. */
  crumbs?: ReactNode
  /** Current-page name shown in the breadcrumb (wrap in a span for mono, etc). */
  title: ReactNode
  /** Registers "viewing" presence on a page `lib/object-routes.ts` doesn't
   * list; the others are recognised by their route. */
  presence?: { type: string; id: string }
  /** The action ribbon (#507), laid out in this order - see
   * `components/action-ribbon.tsx`. Creation buttons (Add IP, Add device):
   * solid primary, first. */
  add?: ReactNode
  /** `<EditButton/>`, right after Add. */
  edit?: ReactNode
  /** The page's everyday buttons (Connect, Topology, Show on floor plan). */
  actions?: ReactNode
  /** Menu items for the Export menu: spec sheet, PDF report, print label.
   * The route's Import / Export joins them on its own. */
  exports?: ReactNode
  /** Menu items for the More menu: Clone, Sync from type, Move. Plan a
   * change joins them on its own. */
  more?: ReactNode
  /** `<DeleteButton/>` - always last. */
  remove?: ReactNode
  /** The title/stat strip under the header - page-specific. */
  hero?: ReactNode
  tabs: DetailTabItem[]
  tab: string
  onTabChange: (value: string) => void
  /** `<DetailTab value=…>` panes. */
  children: ReactNode
}) {
  usePageTitle(nodeText(title))
  const io = useDetailIO()
  const problems = useObjectProblems(nodeText(title))
  const plan = usePlanFromObject()
  const before = useProblemsBefore(tab, onTabChange)
  const planning = useObjectPlanning(
    before.target
      ? withTab(tabs, BEFORE_TAB, "Problems before", before.count)
      : tabs,
    before.tab,
    before.onTabChange
  )
  const grouped = planning.tabs.some((t) => t.group)
  // The route says what the page is about, the same way its edit page does;
  // `presence` is for a page the route table doesn't know.
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const shown = pageObject(pathname)
  useRegisterPresence(
    shown?.objectType ?? presence?.type ?? "",
    shown?.id ?? presence?.id,
    "viewing"
  )

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col">
      {/* The actions take the room beside the breadcrumb and wrap onto more
          rows when they need them, or move under it when less than 18rem is
          left. A scrolling strip hid them past its edge with no cue. */}
      <header className="flex min-h-14 shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-2 lg:px-6">
        <nav className="flex max-w-full min-w-0 items-center gap-1.5 text-xs text-muted-foreground [&>*]:shrink-0">
          <Button variant="ghost" size="sm" asChild className="h-6 px-1">
            <Link to={backTo} params={backParams} search={backSearch}>
              <ChevronLeft className="h-3 w-3" /> {backLabel}
            </Link>
          </Button>
          {crumbs && (
            <>
              <ChevronRight className="h-3 w-3 opacity-60" />
              {crumbs}
            </>
          )}
          <ChevronRight className="h-3 w-3 opacity-60" />
          <span className="min-w-0 shrink! truncate font-semibold tracking-tight text-foreground">
            {title}
          </span>
          <ObjectSiteNote />
          <PartOfDeployment />
        </nav>
        <div className="flex min-w-[min(100%,18rem)] flex-1 flex-wrap items-center justify-end gap-1.5">
          {/* First: it comes after the page, and moves nothing beside it. */}
          {problems.button}
          <PlannedForRoute />
          <ChangeSetMark />
          {actions}
          {(exports || io.available) && (
            <ExportMenu>
              {exports}
              {exports && io.available && <DropdownMenuSeparator />}
              {io.items}
            </ExportMenu>
          )}
          {/* Plan a change is route-derived: it joins the menu on a detail
              page whose type can be planned. */}
          {(more || plan.available) && (
            <MoreMenu>
              {more}
              {more && plan.available && <DropdownMenuSeparator />}
              {plan.available && (
                <DropdownMenuItem onSelect={plan.start}>
                  <CalendarClock className="h-3.5 w-3.5" /> Plan a change
                </DropdownMenuItem>
              )}
            </MoreMenu>
          )}
          {add}
          {edit}
          {remove}
          {io.dialog}
          {problems.dialog}
        </div>
      </header>

      <ReportedProvider reported={problems.reported}>{hero}</ReportedProvider>
      {problems.line}
      {before.line}

      {planning.target && (
        <ObjectOverdueWarning
          objectType={planning.target.objectType}
          objectId={planning.target.id}
        />
      )}

      {/* gap-0 kills the Tabs primitive's default gap-2 - it added an 8px dead
          zone between the tab strip and every pane (glaring on bare panes that
          draw their own sub-bar flush under the strip). */}
      <Tabs
        value={planning.tab}
        onValueChange={planning.onTabChange}
        className="flex min-h-0 min-w-0 flex-1 flex-col gap-0"
      >
        {/* Grouped tabs stay on one row. Plain ones wrap rather than scroll,
            so a narrow window still shows Journal and Change log instead of
            hiding them past the edge. */}
        <div className="flex min-h-10 min-w-0 shrink-0 items-center gap-2 border-b border-border px-4 py-1 lg:px-6">
          {grouped ? (
            <GroupedTabs
              value={planning.tab}
              onValueChange={planning.onTabChange}
              items={planning.tabs}
            />
          ) : (
            <SegmentedTabs
              value={planning.tab}
              onValueChange={planning.onTabChange}
              items={planning.tabs}
              wrap
            />
          )}
          {/* The shell's tabs are outside a page's own allow-list, so they
              can't be a page's pinned default. */}
          {planning.tab !== PLANNING_TAB && planning.tab !== BEFORE_TAB && (
            <DefaultTabButton current={planning.tab} />
          )}
        </div>
        {children}
        {before.target && (
          <DetailTab value={BEFORE_TAB}>
            <ProblemsBefore key={before.target.id} target={before.target} />
          </DetailTab>
        )}
        {planning.target && (
          <DetailTab value={PLANNING_TAB}>
            <ObjectPlanningPanel
              objectType={planning.target.objectType}
              objectId={planning.target.id}
            />
          </DetailTab>
        )}
      </Tabs>
    </div>
  )
}

/** One tab pane inside DetailShell - the canonical scrollable, padded body.
 * Pass `bare` for full-bleed content that lays out its own rail/table.
 *
 * A bare pane is a flex row, and a flex item's default `min-width: auto` is
 * its content's width: a pane root without `min-w-0` grew to its widest
 * table, ran past the viewport and was clipped, row actions and all, with no
 * scrollbar (#132, then the prefix IPs tab). The tab now gives every direct
 * child `min-w-0`, so wide content scrolls inside the pane's own containers. */
export function DetailTab({
  value,
  bare = false,
  className,
  children,
}: {
  value: string
  bare?: boolean
  className?: string
  children: ReactNode
}) {
  return (
    <TabsContent
      value={value}
      className={cn(
        bare
          ? "m-0 flex min-h-0 min-w-0 flex-1 [&>*]:min-w-0"
          : "m-0 min-w-0 flex-1 overflow-auto p-4 lg:p-6",
        className
      )}
    >
      {children}
    </TabsContent>
  )
}

/** How many columns the stat rail lays its `DetailStat`s out in. `3` stays
 * two-up on narrow viewports. Only the SLA page keeps a stat rail; every
 * other page puts its facts in the Overview cards. */
export type DetailStatCols = 1 | 2 | 3

const STAT_COLS: Record<DetailStatCols, string> = {
  1: "grid-cols-1",
  2: "grid-cols-2",
  3: "grid-cols-2 sm:grid-cols-3",
}

/**
 * The hero strip under the breadcrumb header - pass it to `DetailShell`'s
 * `hero`. It owns the section wrapper, the page's single `<h1>` and its size,
 * and the stat rail, so a detail page only supplies content.
 *
 * The title is **always** an `<h1>` at `text-2xl font-semibold tracking-tight`.
 * This was hand-rolled 42× and had drifted to four sizes (`text-lg` …
 * `text-3xl`) and three elements (`div`/`span`/`h1`) for the same role; one
 * page had no title at all. Don't reintroduce a size override - if a title
 * needs the mono face (IP, CIDR, ASN, interface, circuit ID) pass `mono`, and
 * if it needs to *be* a coloured catalog badge pass the `ColorBadge` as
 * `title`: the badge sizes itself, and the `<h1>` still lands in the outline.
 *
 * Slots render top-to-bottom in the left column - title row (title + inline
 * `badges`), `subtitle`, `tags`, `description`, `children` - with `stats` in
 * the right-hand rail.
 */
export function DetailHero({
  title,
  mono = false,
  badges,
  subtitle,
  tags,
  description,
  stats,
  statCols = 2,
  image,
  children,
}: {
  /** A small picture before the title: the hardware's generated 3D view. */
  image?: string | null
  /** The object's identity. Rendered as the page's `<h1>`. */
  title: ReactNode
  /** Mono face for the title - identifiers, not names. */
  mono?: boolean
  /** Status/state chips inline after the title (they wrap with it). */
  badges?: ReactNode
  /** One secondary line under the title: a parent link, a facility ID, ports,
   * a second row of chips. Muted 13px - wrap in your own span/Link to override
   * the face or colour. */
  subtitle?: ReactNode
  /** `<TagList tags={…} />`. */
  tags?: ReactNode
  /** Free-text description. Falsy (including `""`) renders nothing. */
  description?: ReactNode
  /** `<DetailStat/>`s for the rail - the `<dl>` is the primitive's. */
  stats?: ReactNode
  /** Rail column count. Defaults to 2. */
  statCols?: DetailStatCols
  /** Anything else belonging in the left column, below the description. */
  children?: ReactNode
}) {
  return (
    <section className="flex shrink-0 flex-wrap items-start gap-x-10 gap-y-3 border-b border-border px-6 py-4">
      {image && (
        // The hardware's 3D view, rendered from its model: a picture of
        // what the page is about, not a fact (no stat rail).
        <img
          src={image}
          alt=""
          className="-mr-6 h-14 w-auto max-w-40 shrink-0 object-contain"
        />
      )}
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-3">
          <h1
            // flex + items-center: a node title (a ColorBadge for a coloured
            // catalog object) would otherwise sit on the h1's baseline inside
            // a 32px line box and read as misaligned next to its badges.
            className={cn(
              "flex items-center text-2xl font-semibold tracking-tight",
              mono && "font-mono"
            )}
          >
            {title}
          </h1>
          {badges}
          <ProblemHeroBadge />
        </div>
        {/* Subtitle chips and tags share one row (a hairline between them
            when both are present) - stacking them one per line made a device
            hero four rows tall before any content. `empty:hidden` because a
            slot often holds a component that decides for itself whether it
            has anything to draw. */}
        {(subtitle || tags) && (
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground empty:hidden">
            {subtitle}
            {subtitle && tags && (
              <span className="h-4 w-px bg-border" aria-hidden />
            )}
            {tags}
          </div>
        )}
        {description && (
          <p className="mt-1.5 max-w-2xl text-[13px] text-muted-foreground empty:hidden">
            {description}
          </p>
        )}
        {children && <div className="mt-2 empty:hidden">{children}</div>}
      </div>
      {stats && (
        <dl
          className={cn(
            "ml-auto grid gap-x-8 gap-y-3 text-[13px]",
            STAT_COLS[statCols]
          )}
        >
          {stats}
        </dl>
      )}
    </section>
  )
}

/** The label/value pair used in a detail hero's stat rail (was copied ~26×). */
export function DetailStat({
  label,
  value,
}: {
  label: string
  value: ReactNode
}) {
  return (
    <div>
      <dt className="text-[10px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
        {label}
      </dt>
      <dd className="mt-0.5 text-[13px]">{value}</dd>
    </div>
  )
}

/** Mark the current tab as the one to open on for this page type
 * (#5). Stored per-user in localStorage keyed by the route pattern, and read by
 * `useUrlTab` when a page is opened without an explicit `?tab=`. */
function DefaultTabButton({ current }: { current: string }) {
  const { pinned, setPinned } = useDefaultTabPref()
  const isPinned = pinned === current
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          className={cn(
            "ml-auto shrink-0 self-center",
            isPinned ? "text-foreground" : "text-muted-foreground/60"
          )}
          aria-label="Set as default tab"
          aria-pressed={isPinned}
          onClick={() => setPinned(isPinned ? null : current)}
        >
          <House className={cn("h-3.5 w-3.5", isPinned && "fill-current")} />
        </Button>
      </TooltipTrigger>
      <TooltipContent variant="panel">
        {isPinned ? "Default tab" : "Set as default tab"}
      </TooltipContent>
    </Tooltip>
  )
}
