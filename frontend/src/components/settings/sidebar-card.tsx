import { useState } from "react"
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  pointerWithin,
  useDndContext,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core"
import type { CollisionDetection, DragEndEvent } from "@dnd-kit/core"
import {
  SortableContext,
  arrayMove,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import {
  Bookmark,
  ChevronDown,
  GripVertical,
  LayoutDashboard,
} from "lucide-react"
import { toast } from "sonner"

import {
  EntryIcon,
  useSidebarModel,
  type SidebarEntry,
  type SidebarSection,
} from "@/components/app-sidebar"
import { SettingsCard } from "@/components/settings/settings-card"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { useMenuLook } from "@/lib/menu-look"
import { useUserPrefs } from "@/lib/use-user-prefs"
import {
  listSidebar,
  moveToBottom,
  moveToMain,
  orderSections,
  parseLayout,
  placeSections,
  placeSidebar,
  setBottomOrder,
  setHidden,
  setItemOrder,
  setSectionOrder,
} from "@/lib/sidebar-layout"
import type { PlacedSidebar, SidebarLayout } from "@/lib/sidebar-layout"
import { cn } from "@/lib/utils"

/** What a drag carries, and what it can be dropped on. */
type Zone = "main" | "bottom"
type Spot =
  | { type: "zone"; zone: Zone }
  /** A section, in either part. */
  | { type: "section"; zone: Zone; id: string }
  /** A page with its own row at the bottom. */
  | { type: "page"; zone: "bottom"; id: string }
  /** A page in its section. */
  | { type: "entry"; id: string; section: string; cluster: number }

const spotOf = (x: { data: { current?: unknown } } | null | undefined) =>
  x?.data.current as Spot | undefined

/** Two rows a drag swaps in place, rather than one moving to another part. */
function sameList(a: Spot, b: Spot): boolean {
  if (a.type === "entry")
    return (
      b.type === "entry" && a.section === b.section && a.cluster === b.cluster
    )
  if (b.type === "entry") return false
  return a.zone === b.zone
}

/** What the pointer is on: a page among its own, else a row of the part it is
 * over, else that part. */
const collide: CollisionDetection = (args) => {
  const from = spotOf(args.active)
  if (!from) return []
  const only = (keep: (s: Spot) => boolean) => ({
    ...args,
    droppableContainers: args.droppableContainers.filter((c) => {
      const s = spotOf(c)
      return !!s && keep(s)
    }),
  })
  if (from.type === "entry") {
    const own = pointerWithin(only((s) => sameList(from, s)))
    if (own.length > 0) return own
  }
  // The part the pointer is in or beside: under the list is still the bottom.
  const y = args.pointerCoordinates?.y
  const zones = only((s) => s.type === "zone").droppableContainers.flatMap(
    (c) => {
      const box = args.droppableRects.get(c.id)
      return box ? [{ id: c.id, box, spot: spotOf(c) }] : []
    }
  )
  if (y === undefined) return []
  const bottom = zones.find(
    (z) => z.spot?.type === "zone" && z.spot.zone === "bottom"
  )
  const into =
    bottom && y >= bottom.box.top ? bottom : zones.find((z) => z !== bottom)
  if (into?.spot?.type !== "zone") return []
  const over = into.spot
  const part = [{ id: into.id }]
  // A page goes back to its section wherever in the list it is dropped.
  if (over.zone === "main" && from.type !== "section") return part
  // By the pointer, not the dragged row's middle: an open section is tall.
  const rows = only(
    (s) => (s.type === "section" || s.type === "page") && s.zone === over.zone
  ).droppableContainers.flatMap((c) => {
    const box = args.droppableRects.get(c.id)
    return box ? [{ id: c.id, box }] : []
  })
  if (rows.length === 0) return part
  const moving = from.type === "entry" || from.zone !== over.zone
  // Coming from elsewhere, past the last row is the end of the part.
  if (moving && y > Math.max(...rows.map((r) => r.box.bottom))) return part
  const off = (box: { top: number; height: number }) =>
    Math.abs(y - (box.top + box.height / 2))
  rows.sort((a, b) => off(a.box) - off(b.box))
  return [{ id: rows[0].id }]
}

/**
 * Preferences → Sidebar (#285): hide sections or single pages, drag them into
 * your own order, with the result previewed beside the list. Saved to your
 * account, so it follows you to every browser. Hiding only tidies the menu -
 * every page still opens by URL, search and links, and access is unchanged.
 * The side panel menu has a second part, which stays at the bottom (#589).
 */
export function SidebarCard() {
  const bottom = useMenuLook().style === "side"
  const model = useSidebarModel()
  const { values, userSet, setPrefs, saving } = useUserPrefs()
  const saved = parseLayout(values.sidebar)
  // undefined = untouched; the draft is the whole layout once edited.
  const [draft, setDraft] = useState<SidebarLayout | null | undefined>()
  const current = draft === undefined ? saved : draft
  const dirty =
    draft !== undefined && JSON.stringify(draft) !== JSON.stringify(saved)
  const hidden = new Set(current?.hidden ?? [])
  const placed: PlacedSidebar<SidebarEntry, SidebarSection> = bottom
    ? placeSections<SidebarEntry, SidebarSection>(model, current)
    : {
        main: orderSections<SidebarEntry, SidebarSection>(model, current),
        bottom: [],
      }
  const bottomIds = placed.bottom.map((r) => r.id)
  const preview: typeof placed = bottom
    ? placeSidebar<SidebarEntry, SidebarSection>(model, current)
    : {
        main: listSidebar<SidebarEntry, SidebarSection>(model, current),
        bottom: [],
      }
  const [open, setOpen] = useState<string | null>(null)

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } })
  )
  const onDragEnd = (e: DragEndEvent) => {
    const from = spotOf(e.active)
    const over = spotOf(e.over)
    if (!from || !over || from.type === "zone") return
    if (from.type === "entry") {
      if (over.type === "entry") reorderEntries(from, over.id)
      else if (over.zone === "bottom") toBottom(from.id, over)
      return
    }
    if (over.type === "entry") return
    if (over.zone === "bottom") {
      if (from.zone !== "bottom") return toBottom(from.id, over)
      const a = bottomIds.indexOf(from.id)
      const b = over.type === "zone" ? -1 : bottomIds.indexOf(over.id)
      if (a >= 0 && b >= 0 && a !== b)
        setDraft(setBottomOrder(current, arrayMove(bottomIds, a, b)))
      return
    }
    if (from.type === "page")
      return setDraft(moveToMain(current, bottomIds, from.id))
    toMain(from, over)
  }
  const toBottom = (id: string, over: Spot) =>
    setDraft(
      moveToBottom(
        current,
        bottomIds,
        id,
        over.type === "zone" ? undefined : over.id
      )
    )
  const toMain = (from: Spot & { type: "section" }, over: Spot) => {
    const ids = placed.main.map((s) => s.id)
    const at = over.type === "section" ? ids.indexOf(over.id) : ids.length
    const was = ids.indexOf(from.id)
    if (was === at) return
    if (was >= 0) ids.splice(at, 0, ...ids.splice(was, 1))
    else ids.splice(at, 0, from.id)
    // The order names every section, so one that moves up later has a place.
    const rest = orderSections<SidebarEntry, SidebarSection>(model, current)
      .map((s) => s.id)
      .filter((id) => !ids.includes(id))
    const next =
      from.zone === "bottom" ? moveToMain(current, bottomIds, from.id) : current
    setDraft(setSectionOrder(next, [...ids, ...rest]))
  }
  const reorderEntries = (from: Spot & { type: "entry" }, to: string) => {
    const section = [
      ...placed.main,
      ...placed.bottom.flatMap((r) => (r.kind === "section" ? r.section : [])),
    ].find((s) => s.id === from.section)
    if (!section || from.id === to) return
    // The section's full entry order, with this cluster's run replaced.
    const all = section.clusters.flatMap((c, i) => {
      const ids = c.items.map((it) => it.id)
      return i === from.cluster
        ? arrayMove(ids, ids.indexOf(from.id), ids.indexOf(to))
        : ids
    })
    setDraft(setItemOrder(current, section.id, all))
  }
  const toggle = (id: string, show: boolean) =>
    setDraft(setHidden(current, id, !show))

  const save = () => setPrefs({ sidebar: current }, () => setDraft(undefined))
  const reset = () =>
    setPrefs({ sidebar: null }, () => {
      setDraft(undefined)
      toast.success("Sidebar reset")
    })

  const sectionRow = (section: SidebarSection, zone: Zone) => (
    <SectionRow
      key={section.id}
      section={section}
      zone={zone}
      shown={!hidden.has(section.id)}
      hidden={hidden}
      expanded={open === section.id}
      onExpand={() => setOpen((o) => (o === section.id ? null : section.id))}
      onToggle={toggle}
    />
  )

  return (
    <SettingsCard
      className="max-w-5xl"
      title="Sidebar"
      description={
        bottom
          ? "Hide and reorder menu sections and pages, and choose what stays at the bottom. Hidden pages still open by link."
          : "Hide and reorder menu sections and pages. Hidden pages still open by link."
      }
      onSave={save}
      dirty={dirty}
      saving={saving}
      footer={
        <Button
          variant="ghost"
          size="sm"
          disabled={saving || !userSet.includes("sidebar")}
          onClick={reset}
        >
          Reset to default
        </Button>
      }
    >
      <div
        className={cn(
          "grid gap-4",
          bottom
            ? "lg:grid-cols-[minmax(0,1fr)_26rem]"
            : "md:grid-cols-[minmax(0,1fr)_16rem]"
        )}
      >
        <DndContext
          sensors={sensors}
          collisionDetection={collide}
          // The bottom sits low on the page: scroll only right at its edge, so
          // the row aimed at stays under the pointer.
          autoScroll={{ threshold: { x: 0, y: 0.08 } }}
          onDragEnd={onDragEnd}
        >
          <div className="grid content-start gap-3">
            <DropZone zone="main" ids={placed.main.map((s) => s.id)}>
              {placed.main.map((s) => sectionRow(s, "main"))}
            </DropZone>
            {bottom && (
              <div className="grid gap-1 border-t border-border pt-3">
                <div className="text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Bottom
                </div>
                <DropZone zone="bottom" ids={bottomIds}>
                  {placed.bottom.map((r) =>
                    r.kind === "section" ? (
                      sectionRow(r.section, "bottom")
                    ) : (
                      <PageRow
                        key={r.id}
                        entry={r.item}
                        from={r.from.label}
                        shown={!hidden.has(r.id)}
                        onToggle={toggle}
                      />
                    )
                  )}
                </DropZone>
              </div>
            )}
          </div>
          <DragOverlay dropAnimation={null}>
            <DraggedRow menu={model} />
          </DragOverlay>
        </DndContext>
        {bottom ? (
          <SidePanelPreview menu={preview} opened={open} />
        ) : (
          <SidebarPreview menu={preview} />
        )}
      </div>
    </SettingsCard>
  )
}

/** One part of the menu, as a list to drag in, out of and around. */
function DropZone({
  zone,
  ids,
  children,
}: {
  zone: Zone
  ids: string[]
  children: React.ReactNode
}) {
  const drop = useDroppable({
    id: `zone:${zone}`,
    data: { type: "zone", zone } satisfies Spot,
  })
  // A page of a section only leaves it for the bottom.
  const takes = zone === "bottom" || spotOf(drop.active)?.type !== "entry"
  return (
    <SortableContext items={ids} strategy={verticalListSortingStrategy}>
      <ul
        ref={drop.setNodeRef}
        aria-label={zone === "bottom" ? "Bottom" : "Menu"}
        className={cn(
          "grid min-h-9 gap-1 rounded-md",
          drop.isOver && takes && "ring-2 ring-ring/40"
        )}
      >
        {children}
        {ids.length === 0 && (
          <li className="self-center px-2 text-xs text-muted-foreground">
            Drag a section or a page here
          </li>
        )}
      </ul>
    </SortableContext>
  )
}

/** A row of either part, with the line that says a drag from elsewhere lands
 * over it. */
function useRow(spot: Spot & { id: string }) {
  const sortable = useSortable({ id: spot.id, data: spot })
  const { active } = useDndContext()
  const from = spotOf(active)
  const landing = sortable.isOver && !!from && !sameList(from, spot)
  return {
    grip: { ...sortable.attributes, ...sortable.listeners },
    row: {
      ref: sortable.setNodeRef,
      style: {
        transform: CSS.Transform.toString(sortable.transform),
        transition: sortable.transition,
      },
    },
    state: cn(
      "relative",
      sortable.isDragging && "opacity-40",
      landing &&
        "before:absolute before:inset-x-0 before:-top-[3px] before:h-0.5 before:bg-primary"
    ),
  }
}

/** What the pointer holds: the row's name, as it reads in the list. */
function DraggedRow({ menu }: { menu: SidebarSection[] }) {
  const { active } = useDndContext()
  const spot = spotOf(active)
  if (!spot || spot.type === "zone") return null
  const section = menu.find((s) => s.id === spot.id)
  const entry = menu
    .flatMap((s) => s.clusters.flatMap((c) => c.items))
    .find((i) => i.id === spot.id)
  return (
    <div className="flex h-8.5 w-fit cursor-grabbing items-center gap-2 rounded-md border border-border bg-card px-2 text-sm font-medium whitespace-nowrap">
      <GripVertical className="h-3.5 w-3.5 text-muted-foreground" />
      {spot.type === "section" && section ? (
        <section.icon className="size-4 shrink-0 opacity-70" />
      ) : (
        entry && <EntryIcon entry={entry} className="size-4 opacity-70" />
      )}
      {spot.type === "section" ? section?.label : entry?.title}
    </div>
  )
}

function Grip({
  label,
  ...props
}: { label: string } & React.ComponentProps<"button">) {
  return (
    <button
      type="button"
      aria-label={`Reorder ${label}`}
      className="cursor-grab text-muted-foreground active:cursor-grabbing"
      {...props}
    >
      <GripVertical className="h-3.5 w-3.5" />
    </button>
  )
}

/** A page with its own row at the bottom; its section says where it is from. */
function PageRow({
  entry,
  from,
  shown,
  onToggle,
}: {
  entry: SidebarEntry
  from: string
  shown: boolean
  onToggle: (id: string, show: boolean) => void
}) {
  const { grip, row, state } = useRow({
    type: "page",
    zone: "bottom",
    id: entry.id,
  })
  return (
    <li
      {...row}
      className={cn("rounded-md border border-border bg-card", state)}
    >
      <div className="flex items-center gap-2 px-2 py-1.5 text-sm">
        <Grip label={entry.title} {...grip} />
        <span
          className={cn(
            "flex min-w-0 flex-1 items-center gap-2",
            !shown && "text-muted-foreground"
          )}
        >
          <EntryIcon entry={entry} className="size-4 shrink-0 opacity-70" />
          <span className="truncate font-medium whitespace-nowrap">
            {entry.title}
          </span>
          <span className="shrink-0 text-[11px] whitespace-nowrap text-muted-foreground">
            {from}
          </span>
        </span>
        <Switch
          checked={shown}
          onCheckedChange={(v) => onToggle(entry.id, v)}
          aria-label={`Show ${entry.title}`}
        />
      </div>
    </li>
  )
}

function SectionRow({
  section,
  zone,
  shown,
  hidden,
  expanded,
  onExpand,
  onToggle,
}: {
  section: SidebarSection
  zone: Zone
  shown: boolean
  hidden: Set<string>
  expanded: boolean
  onExpand: () => void
  onToggle: (id: string, show: boolean) => void
}) {
  const { grip, row, state } = useRow({
    type: "section",
    zone,
    id: section.id,
  })
  const entries = section.clusters.flatMap((c) => c.items)
  const shownCount = entries.filter((i) => !hidden.has(i.id)).length
  const Icon = section.icon
  return (
    <li
      {...row}
      className={cn("rounded-md border border-border bg-card", state)}
    >
      <div className="flex items-center gap-2 px-2 py-1.5 text-sm">
        <Grip label={section.label} {...grip} />
        <button
          type="button"
          onClick={onExpand}
          aria-expanded={expanded}
          className={cn(
            "flex min-w-0 flex-1 items-center gap-2 text-left",
            !shown && "text-muted-foreground"
          )}
        >
          <Icon className="size-4 shrink-0 opacity-70" />
          <span className="truncate font-medium whitespace-nowrap">
            {section.label}
          </span>
          <span className="num shrink-0 text-[11px] text-muted-foreground">
            {shownCount}/{entries.length}
          </span>
          <ChevronDown
            className={cn(
              "ml-auto size-3.5 shrink-0 opacity-60 transition-transform",
              !expanded && "-rotate-90"
            )}
          />
        </button>
        <Switch
          checked={shown}
          onCheckedChange={(v) => onToggle(section.id, v)}
          aria-label={`Show ${section.label}`}
        />
      </div>
      {expanded && (
        <div className="grid gap-2 border-t border-border px-2 py-2 pl-7">
          {section.clusters.map((cluster, ci) => (
            <div key={cluster.label ?? ci} className="grid gap-0.5">
              {cluster.label && (
                <div className="px-1 text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
                  {cluster.label}
                </div>
              )}
              <SortableContext
                items={cluster.items.map((i) => i.id)}
                strategy={verticalListSortingStrategy}
              >
                <ul className="grid gap-0.5">
                  {cluster.items.map((entry) => (
                    <EntryRow
                      key={entry.id}
                      entry={entry}
                      section={section.id}
                      cluster={ci}
                      shown={!hidden.has(entry.id)}
                      dimmed={!shown}
                      onToggle={onToggle}
                    />
                  ))}
                </ul>
              </SortableContext>
            </div>
          ))}
        </div>
      )}
    </li>
  )
}

function EntryRow({
  entry,
  section,
  cluster,
  shown,
  dimmed,
  onToggle,
}: {
  entry: SidebarEntry
  section: string
  cluster: number
  shown: boolean
  /** The section is hidden, so the entry is too whatever its own switch. */
  dimmed: boolean
  onToggle: (id: string, show: boolean) => void
}) {
  const { grip, row, state } = useRow({
    type: "entry",
    id: entry.id,
    section,
    cluster,
  })
  return (
    <li
      {...row}
      className={cn(
        "flex items-center gap-2 rounded-md bg-card px-1 py-0.5 text-[13px] hover:bg-muted/50",
        state
      )}
    >
      <Grip label={entry.title} {...grip} />
      <span
        className={cn(
          "min-w-0 flex-1 truncate whitespace-nowrap",
          (!shown || dimmed) && "text-muted-foreground"
        )}
      >
        {entry.title}
      </span>
      <Switch
        size="sm"
        checked={shown}
        onCheckedChange={(v) => onToggle(entry.id, v)}
        aria-label={`Show ${entry.title}`}
      />
    </li>
  )
}

/** The standard menu as it will read - section bands and page names, nothing
 * else. */
function SidebarPreview({
  menu,
}: {
  menu: PlacedSidebar<SidebarEntry, SidebarSection>
}) {
  return (
    <div className="grid content-start gap-1.5">
      <PreviewTitle />
      <div
        role="region"
        aria-label="Sidebar preview"
        tabIndex={0}
        className="grid max-h-[42rem] content-start gap-1 overflow-y-auto rounded-lg border border-border bg-sidebar p-2 text-sidebar-foreground"
      >
        <PreviewBand label="Dashboard">
          <LayoutDashboard className="size-3.5 shrink-0 opacity-80" />
        </PreviewBand>
        {menu.main.map((s) => (
          <PreviewSection key={s.id} section={s} />
        ))}
      </div>
    </div>
  )
}

/** The side panel menu as it will read: the sections, with what is kept at the
 * bottom, and beside them the pages of the one picked here or opened in the
 * list. */
export function SidePanelPreview({
  menu,
  opened,
}: {
  menu: PlacedSidebar<SidebarEntry, SidebarSection>
  opened: string | null
}) {
  const [picked, setPicked] = useState<string | null>(null)
  const [followed, setFollowed] = useState(opened)
  if (followed !== opened) {
    setFollowed(opened)
    if (opened) setPicked(opened)
  }
  const sections = [
    ...menu.main,
    ...menu.bottom.flatMap((r) => (r.kind === "section" ? r.section : [])),
  ]
  const shown = sections.find((s) => s.id === picked) ?? sections.at(0)
  const row = (s: SidebarSection) => (
    <button
      key={s.id}
      type="button"
      aria-pressed={s.id === shown?.id}
      onClick={() => setPicked(s.id)}
      className={cn(
        PREVIEW_ROW,
        "hover:bg-sidebar-accent focus-visible:outline-2 focus-visible:outline-ring",
        s.id === shown?.id && "bg-sidebar-band"
      )}
    >
      <s.icon className="size-3.5 shrink-0 opacity-80" />
      <span className="truncate">{s.label}</span>
    </button>
  )
  return (
    <div className="grid content-start gap-1.5">
      <PreviewTitle />
      <div
        role="region"
        aria-label="Sidebar preview"
        className="grid h-[38rem] grid-cols-2 overflow-hidden rounded-lg border border-border bg-sidebar text-sidebar-foreground"
      >
        <div className="flex min-h-0 flex-col border-r border-sidebar-border">
          <div className="grid min-h-0 content-start gap-0.5 overflow-y-auto p-2">
            <div className={PREVIEW_ROW}>
              <Bookmark className="size-3.5 shrink-0 opacity-80" />
              Favorites
            </div>
            <div className={PREVIEW_ROW}>
              <LayoutDashboard className="size-3.5 shrink-0 opacity-80" />
              Dashboard
            </div>
            {menu.main.map(row)}
          </div>
          {menu.bottom.length > 0 && (
            <div className="mt-auto grid max-h-1/2 shrink-0 gap-0.5 overflow-y-auto border-t border-sidebar-border p-2">
              {menu.bottom.map((r) =>
                r.kind === "section" ? (
                  row(r.section)
                ) : (
                  <div key={r.id} className={PREVIEW_ROW}>
                    <EntryIcon
                      entry={r.item}
                      className="size-3.5 shrink-0 opacity-80"
                    />
                    <span className="truncate">{r.item.title}</span>
                  </div>
                )
              )}
            </div>
          )}
        </div>
        <div
          key={shown?.id}
          tabIndex={0}
          role="group"
          aria-label={shown ? `Pages of ${shown.label}` : "Pages"}
          className="min-h-0 overflow-y-auto p-2"
        >
          {shown && (
            <>
              <div className="px-2 pb-1 text-[12px] font-semibold">
                {shown.label}
              </div>
              <PreviewPages section={shown} />
            </>
          )}
        </div>
      </div>
    </div>
  )
}

const PREVIEW_ROW =
  "flex h-6 w-full items-center gap-1.5 rounded-md px-2 text-left text-[12px] font-medium"

function PreviewTitle() {
  return (
    <div className="text-[10px] font-semibold tracking-wide text-muted-foreground uppercase">
      Preview
    </div>
  )
}

function PreviewSection({ section: s }: { section: SidebarSection }) {
  return (
    <div className="grid gap-0.5">
      <PreviewBand label={s.label}>
        <s.icon className="size-3.5 shrink-0 opacity-80" />
      </PreviewBand>
      <PreviewPages section={s} />
    </div>
  )
}

function PreviewPages({ section: s }: { section: SidebarSection }) {
  return (
    <div className="grid gap-0.5">
      {s.clusters.map((c, i) => (
        <div key={c.label ?? i} className="grid pl-2">
          {c.label && (
            <div className="pt-0.5 text-[9px] font-bold tracking-[0.1em] text-primary uppercase">
              {c.label}
            </div>
          )}
          {c.items.map((item) => (
            <div
              key={item.id}
              className="truncate py-px text-[12px] whitespace-nowrap"
            >
              {item.title}
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

function PreviewBand({
  label,
  children,
}: {
  label: string
  /** Its icon. */
  children: React.ReactNode
}) {
  return (
    <div className="flex h-6 items-center gap-1.5 rounded-md bg-sidebar-band px-2 text-[12px] font-semibold">
      {children}
      <span className="truncate">{label}</span>
    </div>
  )
}
