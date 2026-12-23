import { toSetting } from "@/lib/settings-catalog"
import { Link } from "@tanstack/react-router"
import {
  AlignHorizontalJustifyCenter,
  AlignHorizontalJustifyEnd,
  AlignHorizontalJustifyStart,
  ArrowLeftRight,
  ArrowUpDown,
  ArrowUpRight,
  Cable,
  Columns2,
  Layers,
  Minimize2,
  Rows2,
  Ungroup,
  Crosshair,
  EyeOff,
  PanelLeft,
  Pencil,
  RectangleHorizontal,
  Square,
  Trash2,
  Type,
  Unplug,
  Waypoints,
} from "lucide-react"

import {
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuShortcut,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import type { MenuKeys } from "@/components/pointer-menu"
import { cn } from "@/lib/utils"
import { COLOR_PRESETS } from "@/components/ui/color-picker"
import { bandLook } from "./diagram/band-node"
import { frameTarget, STRIP_SIDE_ITEMS } from "./diagram/chassis-node"
import { LINE_LOOKS } from "./diagram/line-tabs"
import type { LineType, Side } from "./diagram/types"
import { SWATCH_NAMES } from "./diagram/swatch-names"
import { BAND_PER_ROW_MAX, ZONE_COLORS } from "./view-positions"
import type { BandAlign, BandExits } from "./view-positions"

// The topology map's right-click menus, one set of items per thing clicked,
// for PointerMenu (components/pointer-menu.tsx) to show at the pointer. An
// item reuses the toolbar's icon for the same action (Add ▸ Connected
// devices is Cable here too); an item with no toolbar twin is inset to line
// up with the rest. Each item closes the menu as it runs.

/** How a Diagram card is drawn, for the face items. */
export interface CardFace {
  /** Drawn as its photo now. */
  photo: boolean
  /** Its type has a front photo or faceplate to show. */
  canPhoto: boolean
  /** Where its cables meet it, while it is a photo. */
  anchor: "ports" | "edge"
  onFace: () => void
  onAnchor: () => void
}

export interface DeviceMenuProps {
  /** The device behind the card; null for a card with none (only Hide
   * applies to it). */
  deviceId: string | null
  /** A hand-picked map: devices are added and removed by hand. */
  builder: boolean
  onFocus: () => void
  onAddConnected: () => void
  onRemove: () => void
  onStartSet: () => void
  /** Hide the card, as its eye in the Objects sidebar would. */
  onHide?: () => void
  /** "What if this fails?" (#450): ring what goes down with it. Left out
   * without the device dependency view. */
  onWhatIf?: () => void
  /** The Diagram's own card items; left out on the other tabs. */
  diagram?: {
    /** Photo or card; left out on a grouped map. */
    face?: CardFace
    /** This device's card lines (needs the device change permission). */
    onCardLines?: () => void
    /** The role whose card lines the settings page edits (admins). */
    roleSlug?: string
    /** A member of a virtual chassis: its stack's items. */
    chassis?: ChassisMenu
    /** The line this device's cables take (Default: the band's or the
     * view's); left out on a grouped map. */
    line?: LineChoice
  }
}

/** A virtual chassis' items, on its stack and on its members' cards. */
export interface ChassisMenu {
  id: string
  /** A cluster (#517): its card or frame. `orient` null is its card, and
   * `onUnstack` folds it back into one. */
  kind?: "cluster"
  /** Drawn as a stack now, top to bottom or left to right; null: its
   * members are apart. */
  orient: "v" | "h" | null
  onOrient: (orient: "v" | "h") => void
  onUnstack: () => void
  /** Stacked: the side its name strip runs along, and moving it. */
  side?: Side
  onSide?: (side: Side) => void
  /** Hide every member of the stack. */
  onHide?: () => void
  /** Placed on a hand-picked map: take it off. */
  onRemove?: () => void
}

/** Right-click on a device card. */
export function DeviceMenuItems({
  deviceId: id,
  builder,
  onFocus,
  onAddConnected,
  onRemove,
  onStartSet,
  onHide,
  onWhatIf,
  diagram: d,
}: DeviceMenuProps) {
  const extras =
    !!id &&
    !!d &&
    !!(d.face || d.line || d.onCardLines || d.roleSlug || d.chassis)
  return (
    <>
      {id && (
        <>
          <DropdownMenuItem asChild>
            <Link to="/devices/$id" params={{ id }}>
              <ArrowUpRight /> Open device
            </Link>
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={onFocus}>
            <Crosshair /> Focus
          </DropdownMenuItem>
          {onWhatIf && (
            <DropdownMenuItem onSelect={onWhatIf}>
              <Unplug /> What if this fails?
            </DropdownMenuItem>
          )}
          <DropdownMenuSeparator />
          {builder ? (
            <>
              <DropdownMenuItem onSelect={onAddConnected}>
                <Cable /> Add connected devices
              </DropdownMenuItem>
              <DropdownMenuItem inset onSelect={onRemove}>
                Remove from map
                <DropdownMenuShortcut>Del</DropdownMenuShortcut>
              </DropdownMenuItem>
            </>
          ) : (
            <DropdownMenuItem inset onSelect={onStartSet}>
              Start hand-picked map
            </DropdownMenuItem>
          )}
        </>
      )}
      {onHide && (
        <DropdownMenuItem onSelect={onHide}>
          <EyeOff /> Hide
          <DropdownMenuShortcut>H</DropdownMenuShortcut>
        </DropdownMenuItem>
      )}
      {extras && (
        <>
          <DropdownMenuSeparator />
          {d.face && <FaceItems face={d.face} />}
          {d.line && <LineSubmenu {...d.line} />}
          {d.onCardLines && (
            <DropdownMenuItem inset onSelect={d.onCardLines}>
              Card lines…
            </DropdownMenuItem>
          )}
          {d.roleSlug && (
            <DropdownMenuItem inset asChild>
              <Link
                {...toSetting("devices.card-lines")}
                search={{ tab: "topology", role: d.roleSlug }}
              >
                Role card lines
              </Link>
            </DropdownMenuItem>
          )}
          {d.chassis && (
            <DropdownMenuSub>
              <DropdownMenuSubTrigger>
                <Layers /> Virtual chassis
              </DropdownMenuSubTrigger>
              <DropdownMenuSubContent className="min-w-40">
                <ChassisMenuItems {...d.chassis} />
              </DropdownMenuSubContent>
            </DropdownMenuSub>
          )}
        </>
      )}
    </>
  )
}

/** Right-click on a virtual chassis' stack (and its members' Virtual
 * chassis sub-menu): open it, stack it top to bottom or left to right, or
 * draw its members apart, move its name to another side; hide it or, where
 * it was placed, take it off. */
export function ChassisMenuItems({
  id,
  kind,
  orient,
  onOrient,
  onUnstack,
  side,
  onSide,
  onHide,
  onRemove,
}: ChassisMenu) {
  return (
    <>
      <DropdownMenuItem asChild>
        <Link to={frameTarget({ kind }).to} params={{ id }}>
          <ArrowUpRight /> {frameTarget({ kind }).label}
        </Link>
      </DropdownMenuItem>
      <DropdownMenuSeparator />
      <DropdownMenuRadioGroup
        value={orient ?? "off"}
        onValueChange={(v) => {
          if (v === orient) return
          if (v === "v" || v === "h") onOrient(v)
          else onUnstack()
        }}
      >
        <DropdownMenuRadioItem value="v">
          <Rows2 /> Top-down
        </DropdownMenuRadioItem>
        <DropdownMenuRadioItem value="h">
          <Columns2 /> Left-right
        </DropdownMenuRadioItem>
        {kind === "cluster" ? (
          <DropdownMenuRadioItem value="off">
            <Minimize2 /> Collapsed
          </DropdownMenuRadioItem>
        ) : (
          <DropdownMenuRadioItem value="off">
            <Ungroup /> Unstacked
          </DropdownMenuRadioItem>
        )}
      </DropdownMenuRadioGroup>
      {orient && side && onSide && (
        <DropdownMenuSub>
          <DropdownMenuSubTrigger inset>Name</DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="min-w-36">
            <DropdownMenuRadioGroup
              value={side}
              onValueChange={(v) => {
                const pick = STRIP_SIDE_ITEMS.find((i) => i.side === v)
                if (pick && v !== side) onSide(pick.side)
              }}
            >
              {STRIP_SIDE_ITEMS.map(({ side: s, label, icon: Icon }) => (
                <DropdownMenuRadioItem key={s} value={s}>
                  <Icon /> {label}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
      )}
      {(onHide || onRemove) && <DropdownMenuSeparator />}
      {onHide && (
        <DropdownMenuItem onSelect={onHide}>
          <EyeOff /> Hide stack
        </DropdownMenuItem>
      )}
      {onRemove && (
        <DropdownMenuItem variant="destructive" onSelect={onRemove}>
          <Trash2 /> Remove from map
        </DropdownMenuItem>
      )}
    </>
  )
}

/** The shortcuts a device menu shows, for PointerMenu's `keys`: H hides
 * the card right-clicked and Del takes it off a hand-picked map, whatever
 * else the canvas has selected. */
export function deviceMenuKeys({
  deviceId,
  builder,
  onRemove,
  onHide,
}: Pick<
  DeviceMenuProps,
  "deviceId" | "builder" | "onRemove" | "onHide"
>): MenuKeys {
  const keys: MenuKeys = {}
  if (onHide) keys.h = onHide
  if (deviceId && builder) {
    keys.Delete = onRemove
    keys.Backspace = onRemove
  }
  return keys
}

/** Photo or card, named for what a pick switches to; and, on a photo,
 * where its cables meet it. */
function FaceItems({ face }: { face: CardFace }) {
  if (!face.photo && !face.canPhoto)
    // Nothing to switch to. Disabled items take no pointer, so the tip
    // hangs on a wrapper.
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <div>
            <DropdownMenuItem inset disabled>
              Show photo
            </DropdownMenuItem>
          </div>
        </TooltipTrigger>
        <TooltipContent side="right" variant="default">
          No photo for this type
        </TooltipContent>
      </Tooltip>
    )
  return (
    <>
      <DropdownMenuItem inset onSelect={face.onFace}>
        {face.photo ? "Show card" : "Show photo"}
      </DropdownMenuItem>
      {face.photo && (
        <DropdownMenuItem inset onSelect={face.onAnchor}>
          {face.anchor === "edge" ? "Cables to ports" : "Cables to edge"}
        </DropdownMenuItem>
      )}
    </>
  )
}

/** Right-click on a site or location card of a grouped map. */
export function GroupMenuItems({
  onOpen,
  onHide,
}: {
  onOpen: () => void
  onHide: () => void
}) {
  return (
    <>
      {/* Drills in on this map: no leave-the-page arrow. */}
      <DropdownMenuItem inset onSelect={onOpen}>
        Open group
      </DropdownMenuItem>
      <DropdownMenuItem onSelect={onHide}>
        <EyeOff /> Hide
        <DropdownMenuShortcut>H</DropdownMenuShortcut>
      </DropdownMenuItem>
    </>
  )
}

/** The shortcut a group menu shows: H hides the group right-clicked. */
export function groupMenuKeys({ onHide }: { onHide: () => void }): MenuKeys {
  return { h: onHide }
}

/** A line's own look in a Diagram view, or the view's (`default`). */
export type LinkLine = LineType | "default"

/** A Line sub-menu: Default, then the four line types. A link's, a
 * card's and a band's (diagram/line-source.ts says which wins). */
export interface LineChoice {
  value: LinkLine
  onChange: (value: LinkLine) => void
}

function LineSubmenu({ value: now, onChange }: LineChoice) {
  return (
    <DropdownMenuSub>
      <DropdownMenuSubTrigger inset>Line</DropdownMenuSubTrigger>
      <DropdownMenuSubContent className="min-w-36">
        <DropdownMenuRadioGroup
          value={now}
          onValueChange={(v) => {
            if (v !== now) onChange(v as LinkLine)
          }}
        >
          <DropdownMenuRadioItem value="default" inset>
            Default
          </DropdownMenuRadioItem>
          {LINE_LOOKS.map(({ value, label, icon: Icon }) => (
            <DropdownMenuRadioItem key={value} value={value}>
              <Icon /> {label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuSubContent>
    </DropdownMenuSub>
  )
}

export interface EdgeMenuProps {
  /** The one cable the line draws; Open cable is offered only then. */
  cableId?: string
  /** A Diagram link: its own line, as its panel's Line row sets it. */
  line?: LineChoice
  /** Hide the line, as its eye in the Objects sidebar would. */
  onHide: () => void
}

/** Right-click on a line: a cable, a bundle, an LLDP neighbour or a BGP
 * session. The last two, and a bundle, have only Hide. */
export function EdgeMenuItems({ cableId, line, onHide }: EdgeMenuProps) {
  return (
    <>
      {cableId && (
        <DropdownMenuItem asChild>
          <Link to="/cables/$id" params={{ id: cableId }}>
            <ArrowUpRight /> Open cable
          </Link>
        </DropdownMenuItem>
      )}
      {line && <LineSubmenu {...line} />}
      {(cableId || line) && <DropdownMenuSeparator />}
      <DropdownMenuItem onSelect={onHide}>
        <EyeOff /> Hide
        <DropdownMenuShortcut>H</DropdownMenuShortcut>
      </DropdownMenuItem>
    </>
  )
}

/** The shortcut a line's menu shows: H hides the line right-clicked. */
export function edgeMenuKeys({
  onHide,
}: Pick<EdgeMenuProps, "onHide">): MenuKeys {
  return { h: onHide }
}

/** A swatch in a band or zone menu. */
interface Swatch {
  /** The stored color; null is a band's neutral grey. */
  value: string | null
  name: string
  className?: string
  style?: React.CSSProperties
}

/** The swatches a band or zone offers: a band adds Neutral, and shows each
 * hue as its edge so slate never reads as the neutral grey. */
export function regionSwatches(kind: "band" | "zone"): Swatch[] {
  const hues = ZONE_COLORS.map((c) => ({
    value: c,
    name: SWATCH_NAMES[c] ?? c,
    style: { background: kind === "band" ? bandLook(c).edge : c },
  }))
  if (kind === "zone") return hues
  return [
    { value: null, name: "Neutral", className: bandLook(null).className },
    ...hues,
  ]
}

/** The counts a row's Cards per row offers, besides Auto and All on one
 * line. A count saved by hand that is none of these is listed too. */
export const PER_ROW_CHOICES = [2, 3, 4, 6, 8, 10, 12, 16, 20, 24] as const

/** Right-click on a band or a zone. */
export function RegionMenuItems({
  kind,
  color,
  exits,
  perRow,
  align,
  line,
  onRename,
  onRecolor,
  onDelete,
}: {
  kind: "band" | "zone"
  /** Its color now (null: a band's neutral grey). */
  color: string | null
  /** A row: where its cables to other bands leave its cards (undefined
   * value: Auto). Left out for side bands and zones. */
  exits?: {
    value: BandExits | undefined
    onChange: (exits: BandExits | undefined) => void
  }
  /** A row: how many cards stand on a line before it wraps (undefined
   * value: Auto). Left out for side bands and zones. */
  perRow?: {
    value: number | undefined
    onChange: (perRow: number | undefined) => void
  }
  /** A row: where its cards line up across its width (undefined value:
   * Auto, centred). Left out for side bands and zones. */
  align?: {
    value: BandAlign | undefined
    onChange: (align: BandAlign | undefined) => void
  }
  /** A Diagram row: the line its cards' cables take (`default`: the
   * view's). Left out for side bands and zones. */
  line?: LineChoice
  onRename: () => void
  onRecolor: (color: string | null) => void
  onDelete: () => void
}) {
  return (
    <>
      <DropdownMenuItem onSelect={onRename}>
        <Pencil /> Rename
      </DropdownMenuItem>
      <div role="group" aria-label="Color" className="flex gap-1 px-2 py-1.5">
        {regionSwatches(kind).map((s) => (
          <Tooltip key={s.name}>
            <TooltipTrigger asChild>
              <DropdownMenuItem
                role="menuitemradio"
                aria-label={s.name}
                aria-checked={s.value === color}
                onSelect={() => onRecolor(s.value)}
                className={cn(
                  "size-5 shrink-0 rounded-sm border p-0 focus:ring-2 focus:ring-ring/60",
                  s.value === color ? "border-foreground" : "border-border",
                  s.className
                )}
                style={s.style}
              />
            </TooltipTrigger>
            <TooltipContent side="bottom" variant="default">
              {s.name}
            </TooltipContent>
          </Tooltip>
        ))}
      </div>
      <DropdownMenuSub>
        <DropdownMenuSubTrigger inset>More colors</DropdownMenuSubTrigger>
        <DropdownMenuSubContent className="p-2">
          <div
            role="group"
            aria-label="More colors"
            className="grid grid-flow-col gap-1"
            style={{ gridTemplateRows: "repeat(5, minmax(0, 1fr))" }}
          >
            {COLOR_PRESETS.map((hex) => (
              <DropdownMenuItem
                key={hex}
                role="menuitemradio"
                aria-label={hex}
                aria-checked={hex === color}
                onSelect={() => onRecolor(hex)}
                className={cn(
                  "size-5 shrink-0 rounded-sm border p-0 focus:ring-2 focus:ring-ring/60",
                  hex === color ? "border-foreground" : "border-transparent"
                )}
                style={{ background: hex }}
              />
            ))}
          </div>
        </DropdownMenuSubContent>
      </DropdownMenuSub>
      {exits && (
        <DropdownMenuSub>
          <DropdownMenuSubTrigger inset>
            Cables to other bands
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="min-w-36">
            <DropdownMenuRadioGroup
              value={exits.value ?? "auto"}
              onValueChange={(v) => {
                const next = v === "v" || v === "h" ? v : undefined
                if (next !== exits.value) exits.onChange(next)
              }}
            >
              <DropdownMenuRadioItem value="auto">
                <Waypoints /> Auto
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="v">
                <ArrowUpDown /> Up and down
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="h">
                <ArrowLeftRight /> Left and right
              </DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
      )}
      {perRow && (
        <DropdownMenuSub>
          <DropdownMenuSubTrigger inset>Cards per row</DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="min-w-36">
            <DropdownMenuRadioGroup
              value={perRow.value === undefined ? "auto" : String(perRow.value)}
              onValueChange={(v) => {
                const n = v === "auto" ? undefined : Number(v)
                if (n !== perRow.value) perRow.onChange(n)
              }}
            >
              <DropdownMenuRadioItem value="auto">Auto</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value={String(BAND_PER_ROW_MAX)}>
                All on one line
              </DropdownMenuRadioItem>
              <DropdownMenuSeparator />
              {[
                ...new Set<number>([
                  ...PER_ROW_CHOICES,
                  ...(perRow.value !== undefined &&
                  perRow.value !== BAND_PER_ROW_MAX
                    ? [perRow.value]
                    : []),
                ]),
              ]
                .sort((a, b) => a - b)
                .map((n) => (
                  <DropdownMenuRadioItem key={n} value={String(n)}>
                    <span className="num">{n}</span>
                  </DropdownMenuRadioItem>
                ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
      )}
      {align && (
        <DropdownMenuSub>
          <DropdownMenuSubTrigger inset>Align</DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="min-w-36">
            <DropdownMenuRadioGroup
              value={align.value ?? "auto"}
              onValueChange={(v) => {
                const next =
                  v === "left" || v === "center" || v === "right"
                    ? v
                    : undefined
                if (next !== align.value) align.onChange(next)
              }}
            >
              <DropdownMenuRadioItem value="auto">Auto</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="left">
                <AlignHorizontalJustifyStart /> Left
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="center">
                <AlignHorizontalJustifyCenter /> Center
              </DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="right">
                <AlignHorizontalJustifyEnd /> Right
              </DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuSubContent>
        </DropdownMenuSub>
      )}
      {line && <LineSubmenu {...line} />}
      <DropdownMenuSeparator />
      <DropdownMenuItem variant="destructive" onSelect={onDelete}>
        <Trash2 /> Delete
      </DropdownMenuItem>
    </>
  )
}

/** Right-click on empty canvas. */
export function PaneMenuItems({
  tab,
  builder,
  notesFull,
  onAddDevices,
  onAddChassis,
  onAddBand,
  onAddZone,
  onAddText,
  onBackToFiltered,
}: {
  tab: "diagram" | "hierarchy"
  builder: boolean
  /** The map holds as many notes as it can. */
  notesFull: boolean
  /** The device list. */
  onAddDevices: () => void
  /** The device list on its virtual chassis. */
  onAddChassis?: () => void
  onAddBand: () => void
  onAddZone: () => void
  onAddText: () => void
  onBackToFiltered: () => void
}) {
  const diagram = tab === "diagram"
  return (
    <>
      <DropdownMenuItem onSelect={onAddDevices}>
        <PanelLeft /> Add devices…
      </DropdownMenuItem>
      {diagram && onAddChassis && (
        <DropdownMenuItem onSelect={onAddChassis}>
          <Layers /> Add virtual chassis…
        </DropdownMenuItem>
      )}
      {diagram && (
        <DropdownMenuItem onSelect={onAddBand}>
          <RectangleHorizontal /> Add band
        </DropdownMenuItem>
      )}
      <DropdownMenuItem onSelect={onAddZone}>
        <Square /> Add zone
      </DropdownMenuItem>
      {diagram && (
        <DropdownMenuItem disabled={notesFull} onSelect={onAddText}>
          <Type /> Add text
        </DropdownMenuItem>
      )}
      {builder && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem inset onSelect={onBackToFiltered}>
            Back to filtered map
          </DropdownMenuItem>
        </>
      )}
    </>
  )
}
