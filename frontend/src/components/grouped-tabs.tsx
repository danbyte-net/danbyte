import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import type { KeyboardEvent, PointerEvent, ReactNode } from "react"
import { ChevronDown, Pin } from "lucide-react"

import {
  buildBar,
  entryHolds,
  headingInto,
  mainTab,
  overflowing,
} from "@/lib/tab-groups"
import type { BarEntry, GroupableTab, Point } from "@/lib/tab-groups"
import { useMe } from "@/lib/use-me"
import { useTabPins } from "@/lib/use-tab-pins"
import { usePagePattern } from "@/lib/use-url-tab"
import { cn } from "@/lib/utils"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

export interface GroupedTab extends GroupableTab {
  count?: number | string | null
  /** What a scan found here and nobody accepted yet, shown beside the count
   * ("2 · 5 found"). */
  found?: number
  /** A small mark after the label (a drift dot). A closed group shows it
   * too, so what it stands for isn't hidden in the menu. */
  marker?: ReactNode
}

type Entry = BarEntry<GroupedTab>

const MORE = "more"
/** The `gap-1` between two entries. */
const GAP = 4
/** Long enough that a pointer passing over the bar opens nothing. */
const OPEN_DELAY = 120
/** Time to cross the gap into the menu, or to come back after a slip. */
const CLOSE_DELAY = 220
/** How long a pointer on its way into the menu may rest on a neighbour. */
const PASSING = 250
/** Movement below this, in px, is a hand on a mouse and not a move. */
const STILL = 12

const entryClass = (active: boolean) =>
  cn(
    "inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-3 text-[13px] font-medium whitespace-nowrap transition-colors",
    active
      ? "bg-muted text-foreground"
      : "text-muted-foreground hover:bg-muted/60 hover:text-foreground data-[state=open]:bg-muted/60 data-[state=open]:text-foreground"
  )

/** "2", "2 · 5 found" or "5 found"; empty when there is nothing to say. */
export function countText({
  count,
  found,
}: Pick<GroupedTab, "count" | "found">) {
  if (!found) return count == null ? "" : String(count)
  const text = `${found.toLocaleString()} found`
  return count ? `${count} · ${text}` : text
}

function Count(of: Pick<GroupedTab, "count" | "found">) {
  const text = countText(of)
  if (!text) return null
  return (
    <>
      {" "}
      <span className="text-[11px] text-muted-foreground/70 tabular-nums">
        {text}
      </span>
    </>
  )
}

/** What is in a group's tabs together; nothing when none has a count. */
export function groupCount(tabs: GroupedTab[]): number | undefined {
  const sum = tabs.reduce((n, t) => n + (Number(t.count) || 0), 0)
  return sum || undefined
}

const groupFound = (tabs: GroupedTab[]) =>
  tabs.reduce((n, t) => n + (t.found ?? 0), 0)

/** The tab last open in each group, per page type and person: what a click on
 * the group's name opens. */
function useLastTabs(page: string | null) {
  const { me } = useMe()
  const key = page ? `danbyte.tabGroups:${me.id ?? ""}:${page}` : null
  const read = useCallback((): Record<string, string> => {
    try {
      return key ? JSON.parse(window.localStorage.getItem(key) ?? "{}") : {}
    } catch {
      return {}
    }
  }, [key])
  const remember = useCallback(
    (group: string, value: string) => {
      const last = read()
      if (!key || last[group] === value) return
      try {
        window.localStorage.setItem(
          key,
          JSON.stringify({ ...last, [group]: value })
        )
      } catch {
        /* no storage: a click opens the group's first tab */
      }
    },
    [key, read]
  )
  return { read, remember }
}

/**
 * The tab bar of a detail page with more tabs than fit a row (#586). Tabs that
 * name a `group` sit in that group's menu; a group's button also names the
 * open tab. Hovering opens a menu, a click on the name opens the tab last used
 * in it, and a touch opens the menu. Each person can pin tabs onto the bar.
 * What doesn't fit moves into a More menu; the open tab always stays.
 *
 * `DetailShell` draws it for a page whose tabs name groups; any other strip is
 * a `SegmentedTabs`.
 */
export function GroupedTabs({
  items,
  value,
  onValueChange,
}: {
  items: readonly GroupedTab[]
  value: string
  onValueChange: (value: string) => void
}) {
  const page = usePagePattern()
  const { pins, toggle } = useTabPins(page)
  const last = useLastTabs(page)
  const bar = buildBar(items, pins)
  const active = bar.findIndex((e) => entryHolds(e, value))

  const openGroup = items.find((t) => t.value === value)?.group
  const { remember } = last
  useEffect(() => {
    if (openGroup) remember(openGroup, value)
  }, [openGroup, value, remember])

  // ── What fits ──
  const nav = useRef<HTMLElement>(null)
  const nodes = useRef(new Map<string, HTMLElement>())
  const [out, setOut] = useState("")
  const measure = () => {
    const width = (key: string) =>
      Math.ceil(nodes.current.get(key)?.getBoundingClientRect().width ?? 0)
    const next = overflowing(
      bar.map((e) => width(e.key)),
      active,
      nav.current?.clientWidth ?? 0,
      width(MORE),
      GAP
    ).join()
    setOut(next)
  }
  const measureRef = useRef(measure)
  // Every render: a count, a name or a pin may have changed a width.
  useLayoutEffect(() => {
    measureRef.current = measure
    measure()
  })
  useEffect(() => {
    const again = () => measureRef.current()
    const observer = new ResizeObserver(again)
    if (nav.current) observer.observe(nav.current)
    if ("fonts" in document) void document.fonts.ready.then(again)
    return () => observer.disconnect()
  }, [])
  const hidden = new Set(out ? out.split(",").map(Number) : [])
  const node = (key: string) => (el: HTMLElement | null) => {
    if (el) nodes.current.set(key, el)
    else nodes.current.delete(key)
  }
  // Out of the row and out of reach, but still measurable.
  const place = (off: boolean) => (off ? "invisible absolute top-0 left-0" : "")

  // ── Opening and closing ──
  const menu = useMenus(nav)

  const choose = (next: string) => {
    onValueChange(next)
    menu.close()
  }

  const press = (entry: Extract<Entry, { kind: "group" }>, isOpen: boolean) => {
    // The open group's own name has nowhere to go: it shows its menu.
    if (isOpen) return menu.press(entry.key)
    const recent = last.read()[entry.name]
    const to =
      mainTab(entry.name, entry.tabs) ??
      entry.tabs.find((t) => t.value === recent) ??
      entry.tabs[0]
    onValueChange(to.value)
    menu.rest(entry.key)
  }

  // A pin moves the tab, so the keyboard follows it to where it went.
  const follow = useRef<string | null>(null)
  const pin = (tab: string, byKeyboard: boolean) => {
    if (byKeyboard) follow.current = tab
    toggle(tab)
    menu.close()
  }
  useEffect(() => {
    if (!follow.current || menu.openKey) return
    const entry = bar.find((e) => entryHolds(e, follow.current!))
    const at = entry && bar.indexOf(entry)
    follow.current = null
    if (entry)
      nodes.current
        .get(hidden.has(at!) ? MORE : entry.key)
        ?.querySelector("button")
        ?.focus()
  })

  const rows = (tabs: GroupedTab[]) =>
    tabs.map((tab) => (
      <TabRow
        key={tab.value}
        tab={tab}
        current={tab.value === value}
        pinned={pins.includes(tab.value)}
        onChoose={() => choose(tab.value)}
        onPin={
          tab.group ? (byKeyboard) => pin(tab.value, byKeyboard) : undefined
        }
      />
    ))

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    // Keys pressed inside an open menu bubble here through React.
    if (!nav.current?.contains(e.target as Node)) return
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
    if (!step) return
    const stops = [
      ...nav.current.querySelectorAll<HTMLElement>("[data-tab-stop]"),
    ].filter((el) => !el.closest("[data-off]"))
    const at = stops.indexOf(e.target as HTMLElement)
    if (at < 0) return
    e.preventDefault()
    stops[(at + step + stops.length) % stops.length].focus()
  }

  const spare = bar.filter((_, i) => hidden.has(i))

  return (
    <nav
      ref={nav}
      aria-label="Tabs"
      onKeyDown={onKeyDown}
      onPointerMove={menu.onPointerMove}
      onPointerLeave={menu.onPointerLeave}
      className="relative flex min-w-0 flex-1 items-center gap-1"
    >
      {bar.map((entry, i) => {
        const isOpen = i === active
        const off = hidden.has(i)
        if (entry.kind === "tab") {
          const { tab, pinned } = entry
          return (
            <span
              key={entry.key}
              ref={node(entry.key)}
              data-off={off || undefined}
              aria-hidden={off || undefined}
              className={cn("relative inline-flex shrink-0", place(off))}
            >
              <button
                type="button"
                data-tab-stop
                aria-current={isOpen ? "page" : undefined}
                onClick={() => onValueChange(tab.value)}
                className={cn(entryClass(isOpen), pinned && "pr-7")}
              >
                {tab.label}
                {tab.marker}
                <Count count={tab.count} found={tab.found} />
              </button>
              {pinned && (
                <button
                  type="button"
                  aria-label={`Unpin ${nameOf(tab)}`}
                  onClick={(e) => pin(tab.value, e.detail === 0)}
                  className="absolute inset-y-0 right-1 my-auto inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground/60 transition-colors hover:text-foreground"
                >
                  <Pin className="size-3 fill-current" />
                </button>
              )}
            </span>
          )
        }
        const shown = entry.tabs.find((t) => t.value === value)
        // The main tab's count stands on the button, and its name isn't
        // said twice.
        const main = mainTab(entry.name, entry.tabs)
        const other = shown !== main ? shown : undefined
        const marker = shown?.marker || entry.tabs.find((t) => t.marker)?.marker
        return (
          <GroupMenu
            key={entry.key}
            nodeRef={node(entry.key)}
            off={off}
            className={place(off)}
            entryKey={entry.key}
            active={isOpen}
            menu={menu}
            onPress={() => press(entry, isOpen)}
            button={
              <>
                {entry.name}
                {other && (
                  <>
                    {" "}
                    <span className="font-normal text-muted-foreground">
                      {other.label}
                    </span>
                  </>
                )}
                {marker}
                {/* The open tab's own beside its name, else the group's. A tab
                    the group is named after counts what is in the others. */}
                <Count
                  count={
                    other
                      ? other.count
                      : (main?.count ?? groupCount(entry.tabs))
                  }
                  found={other ? other.found : groupFound(entry.tabs)}
                />
              </>
            }
          >
            {rows(entry.tabs)}
          </GroupMenu>
        )
      })}
      <GroupMenu
        nodeRef={node(MORE)}
        off={!spare.length}
        className={place(!spare.length)}
        entryKey={MORE}
        active={false}
        menu={menu}
        onPress={() => menu.press(MORE)}
        button="More"
      >
        {spare.map((entry) =>
          entry.kind === "tab" ? (
            rows([entry.tab])
          ) : (
            <DropdownMenuGroup key={entry.key} aria-label={entry.name}>
              <DropdownMenuLabel className="pt-2 pb-1">
                {entry.name}
              </DropdownMenuLabel>
              {rows(entry.tabs)}
            </DropdownMenuGroup>
          )
        )}
      </GroupMenu>
    </nav>
  )
}

const nameOf = (tab: GroupedTab) =>
  typeof tab.label === "string" ? tab.label : "tab"

// ── One menu ─────────────────────────────────────────────────────────────

function GroupMenu({
  nodeRef,
  off,
  className,
  entryKey,
  active,
  menu,
  onPress,
  button,
  children,
}: {
  nodeRef: (el: HTMLElement | null) => void
  /** Not on the bar now: kept only to be measured. */
  off: boolean
  className: string
  entryKey: string
  active: boolean
  menu: Menus
  onPress: () => void
  button: ReactNode
  children: ReactNode
}) {
  const open = menu.openKey === entryKey && !off
  const pointer = useRef("")
  const content = useRef<HTMLDivElement>(null)
  return (
    <span
      ref={nodeRef}
      data-off={off || undefined}
      aria-hidden={off || undefined}
      className={cn("inline-flex shrink-0", className)}
    >
      <DropdownMenu
        modal={false}
        open={open}
        onOpenChange={(next) =>
          next ? menu.openByKey(entryKey) : menu.dismiss(entryKey)
        }
      >
        <DropdownMenuTrigger
          data-tab-stop
          data-tab-group={entryKey}
          aria-current={active ? "page" : undefined}
          className={cn(entryClass(active), "pr-2")}
          onPointerDown={(e) => {
            // The menu opens on hover, so the press is ours to answer.
            pointer.current = e.pointerType
            e.preventDefault()
          }}
          onClick={(e) => {
            const by = e.detail === 0 ? "" : pointer.current
            if (by === "mouse") onPress()
            else if (open) menu.close()
            else menu.openByKey(entryKey)
          }}
          onKeyDown={(e) => {
            if (!open || e.key !== "ArrowDown") return
            e.preventDefault()
            content.current
              ?.querySelector<HTMLElement>('[role="menuitem"]')
              ?.focus()
          }}
        >
          {button}
          <ChevronDown aria-hidden className="size-3.5 opacity-70" />
        </DropdownMenuTrigger>
        <DropdownMenuContent
          ref={content}
          collisionPadding={8}
          // Only a fade: a menu that slides or grows under a moving pointer
          // looks restless, and between two groups even the fade flickers.
          className={cn(
            "w-max min-w-44 data-[side=bottom]:slide-in-from-top-0 data-open:zoom-in-100 data-closed:animate-none!",
            menu.switched && "data-open:animate-none!"
          )}
          {...{
            // Radix passes this through but doesn't type it. A menu that
            // opened under a passing pointer leaves the focus where it was.
            onOpenAutoFocus: (e: Event) => {
              if (menu.byPointer) e.preventDefault()
            },
          }}
          onCloseAutoFocus={(e) => {
            if (!menu.giveBackFocus()) return
            e.preventDefault()
          }}
          onInteractOutside={(e) => {
            // A press on the button is answered by the button.
            const at = e.target
            if (
              at instanceof Element &&
              at.closest(`[data-tab-group="${CSS.escape(entryKey)}"]`)
            )
              e.preventDefault()
          }}
        >
          {children}
        </DropdownMenuContent>
      </DropdownMenu>
    </span>
  )
}

/** One tab in a menu, with its pin. Right arrow reaches the pin, left arrow
 * goes back. */
function TabRow({
  tab,
  current,
  pinned,
  onChoose,
  onPin,
}: {
  tab: GroupedTab
  current: boolean
  pinned: boolean
  onChoose: () => void
  onPin?: (byKeyboard: boolean) => void
}) {
  const row = useRef<HTMLDivElement>(null)
  const pinRef = useRef<HTMLButtonElement>(null)
  const item = () =>
    row.current?.querySelector<HTMLElement>('[role="menuitem"]')
  return (
    <div ref={row} role="none" className="group/row relative">
      <DropdownMenuItem
        aria-current={current ? "page" : undefined}
        aria-keyshortcuts={onPin ? "ArrowRight" : undefined}
        onSelect={onChoose}
        onKeyDown={(e) => {
          if (e.key !== "ArrowRight" || !pinRef.current) return
          e.preventDefault()
          pinRef.current.focus()
        }}
        className={cn(
          "pr-9 text-[13px] group-focus-within/row:bg-accent",
          current && "bg-muted font-medium"
        )}
      >
        <span className="inline-flex items-center gap-1">
          {tab.label}
          {tab.marker}
        </span>
        <span className="ml-auto pl-4">
          <Count count={tab.count} found={tab.found} />
        </span>
      </DropdownMenuItem>
      {onPin && (
        <button
          ref={pinRef}
          type="button"
          role="menuitemcheckbox"
          aria-checked={pinned}
          aria-label={pinned ? `Unpin ${nameOf(tab)}` : `Pin ${nameOf(tab)}`}
          tabIndex={-1}
          onPointerMove={(e) => {
            if (e.pointerType === "mouse")
              e.currentTarget.focus({ preventScroll: true })
          }}
          onClick={(e) => onPin(e.detail === 0)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") e.stopPropagation()
            else if (e.key === "ArrowLeft") {
              e.preventDefault()
              item()?.focus()
            } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault()
              e.stopPropagation()
              const all = [
                ...(e.currentTarget
                  .closest('[role="menu"]')
                  ?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []),
              ]
              const at = all.indexOf(item()!)
              all[at + (e.key === "ArrowDown" ? 1 : -1)]?.focus()
            }
          }}
          className={cn(
            "absolute inset-y-0 right-1 my-auto inline-flex size-6 items-center justify-center rounded-sm text-muted-foreground opacity-0 outline-hidden group-focus-within/row:opacity-100 group-hover/row:opacity-100 hover:text-foreground focus-visible:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 pointer-coarse:opacity-100",
            pinned && "opacity-100"
          )}
        >
          <Pin className={cn("size-3.5", pinned && "fill-current")} />
        </button>
      )}
    </div>
  )
}

// ── Which menu is open ───────────────────────────────────────────────────

type Menus = ReturnType<typeof useMenus>

/**
 * One open menu for the whole bar. A pointer opens one after a short rest,
 * swaps at once to a neighbour while one is open (unless it is on its way into
 * the menu below), and closes it when it goes elsewhere. After a press the bar
 * stays quiet until the pointer really moves, so a menu never drops over what
 * was just opened, nor when a wider button pushes its neighbour under it.
 */
function useMenus(nav: React.RefObject<HTMLElement | null>) {
  const [state, setState] = useState<{
    key: string
    via: "hover" | "press" | "key"
    switched: boolean
  } | null>(null)
  const openTimer = useRef<{ key: string; id: number } | null>(null)
  const closeTimer = useRef(0)
  /** Where the pointer last was, and on which group. */
  const at = useRef<Point & { key: string | null }>({ x: 0, y: 0, key: null })
  /** The last point on the open menu's own button. */
  const left = useRef<Point | null>(null)
  const quiet = useRef<(Point & { key: string | null }) | null>(null)
  const focusBefore = useRef<Element | null>(null)
  /** How the menu that is open, or was last, came to be. */
  const byKey = useRef(false)
  const isOpen = useRef(false)
  useEffect(() => {
    isOpen.current = !!state
  }, [state])

  const stopOpening = () => {
    if (openTimer.current) window.clearTimeout(openTimer.current.id)
    openTimer.current = null
  }
  const stopClosing = () => {
    window.clearTimeout(closeTimer.current)
    closeTimer.current = 0
  }
  const stop = () => {
    stopOpening()
    stopClosing()
  }
  useEffect(() => stop, [])

  const show = (key: string, via: "hover" | "press" | "key") => {
    stop()
    if (!state) focusBefore.current = document.activeElement
    byKey.current = via === "key"
    left.current = null
    setState({ key, via, switched: !!state })
  }
  const showSoon = (key: string, delay: number) => {
    if (openTimer.current?.key === key) return
    stopOpening()
    openTimer.current = {
      key,
      id: window.setTimeout(() => show(key, "hover"), delay),
    }
  }
  const close = () => {
    stop()
    setState(null)
  }
  const closeSoon = () => {
    if (!state || state.via === "key" || closeTimer.current) return
    closeTimer.current = window.setTimeout(close, CLOSE_DELAY)
  }
  /** Close, and leave this group alone until the pointer has left it. */
  const rest = (key: string | null) => {
    quiet.current = { ...at.current, key }
    close()
  }

  const onPointerMove = (e: PointerEvent<HTMLElement>) => {
    if (e.pointerType !== "mouse") return
    const target = e.target as Element
    const here = { x: e.clientX, y: e.clientY }
    if (!nav.current?.contains(target)) {
      // Inside the open menu, which is a React child of the bar.
      at.current = { ...here, key: null }
      return stop()
    }
    const key =
      target.closest<HTMLElement>("[data-tab-group]")?.dataset.tabGroup ?? null
    at.current = { ...here, key }
    if (quiet.current) {
      const moved = Math.hypot(
        here.x - quiet.current.x,
        here.y - quiet.current.y
      )
      if (moved < STILL || (key && key === quiet.current.key)) return
      quiet.current = null
    }
    if (!key) {
      stopOpening()
      return closeSoon()
    }
    if (!state) return showSoon(key, OPEN_DELAY)
    if (key === state.key) {
      left.current = here
      return stop()
    }
    stopClosing()
    const box = document
      .querySelector('[data-slot="dropdown-menu-content"][data-state="open"]')
      ?.getBoundingClientRect()
    if (box && left.current && headingInto(left.current, here, box))
      return showSoon(key, PASSING)
    show(key, "hover")
  }

  const onPointerLeave = (e: PointerEvent<HTMLElement>) => {
    if (e.pointerType !== "mouse") return
    // A button that moved away under a still pointer isn't a pointer leaving.
    if (
      quiet.current &&
      Math.hypot(e.clientX - quiet.current.x, e.clientY - quiet.current.y) > 2
    )
      quiet.current = null
    at.current.key = null
    stopOpening()
    closeSoon()
  }

  return {
    openKey: state?.key ?? null,
    switched: !!state?.switched,
    byPointer: !!state && state.via !== "key",
    onPointerMove,
    onPointerLeave,
    close: () => rest(null),
    rest,
    /** A click on a button whose menu it is: open and stay, or put away. */
    press: (key: string) => {
      if (state?.key === key && state.via === "press") rest(key)
      else show(key, "press")
    },
    openByKey: (key: string) => show(key, "key"),
    dismiss: (key: string) => {
      if (state?.key === key) rest(at.current.key)
    },
    /** After a menu closes: true when the focus is settled here, and Radix
     * must not move it to the button. That is for the keyboard; a pointer that
     * only passed gives the focus back to where it was. */
    giveBackFocus: () => {
      if (isOpen.current || document.activeElement !== document.body)
        return true
      if (byKey.current) return false
      const before = focusBefore.current
      if (before instanceof HTMLElement && before !== document.body)
        before.focus({ preventScroll: true })
      return true
    },
  }
}
