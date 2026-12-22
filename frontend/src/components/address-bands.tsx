import type { CSSProperties, ReactNode } from "react"
import { Link } from "@tanstack/react-router"

import type { PrefixRoleRef } from "@/lib/api"
import { BAND_PAD, textWidth } from "@/lib/address-map"
import { readableText } from "@/lib/color"
import { cn, cssColor } from "@/lib/utils"
import { ColorBadge } from "@/components/cells/color-badge"
import { Badge } from "@/components/ui/badge"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

// The drawing the address maps share: a prefix's Map tab (space-map.tsx) and
// a site's map (site-address-map.tsx). A block is a band as wide as its share
// of the space, in its role's colour, named where the name fits; what sits
// below it carries the colour down.

export const USED_FILL = "bg-rose-100 dark:bg-rose-950/40"
export const FREE_FILL = "bg-emerald-100 dark:bg-emerald-950/40"

export interface Paint {
  className?: string
  style?: CSSProperties
}

/** A role's own colour, with ColorBadge's text colour on it. */
export function rolePaint(role: Pick<PrefixRoleRef, "color">): Paint {
  const color = cssColor(role.color)
  if (!color) return { className: "bg-secondary text-secondary-foreground" }
  return {
    style: { backgroundColor: color, color: readableText(role.color) },
  }
}

/** The colour carried down over space inside a role's block that nothing
 * takes: faint enough for the page's own text colour on any role. */
export function roleTint(role: Pick<PrefixRoleRef, "color">): Paint {
  const color = cssColor(role.color)
  if (!color) return { className: "bg-secondary/50 text-foreground" }
  return {
    className: "text-foreground",
    style: {
      backgroundColor: `color-mix(in oklab, ${color} 22%, var(--background))`,
    },
  }
}

/** Space held for later. */
export const RESERVED_PAINT: Paint = {
  className: "bg-muted/60 text-foreground",
  style: {
    backgroundImage:
      "repeating-linear-gradient(135deg, color-mix(in oklab, var(--muted-foreground) 24%, transparent) 0 2px, transparent 2px 8px)",
  },
}

/** What a band or a tile does; one runs on click, several open a menu. */
export interface MapAction {
  key: string
  label: ReactNode
  icon?: ReactNode
  /** A link … */
  to?: string
  params?: Record<string, string>
  search?: Record<string, string>
  /** … or a call. */
  onSelect?: () => void
}

function ActionLink({
  action,
  children,
  ...rest
}: { action: MapAction; children: ReactNode } & Record<string, unknown>) {
  return (
    <Link
      to={action.to as never}
      params={action.params as never}
      search={action.search as never}
      {...rest}
    >
      {children}
    </Link>
  )
}

/** The items of an action menu. */
export function ActionItems({ actions }: { actions: readonly MapAction[] }) {
  return actions.map((a) =>
    a.to ? (
      <DropdownMenuItem key={a.key} asChild>
        <ActionLink action={a}>
          {a.icon}
          {a.label}
        </ActionLink>
      </DropdownMenuItem>
    ) : (
      <DropdownMenuItem key={a.key} onSelect={a.onSelect}>
        {a.icon}
        {a.label}
      </DropdownMenuItem>
    )
  )
}

/** A tooltip's lines about a block. */
export function BlockTip({
  title,
  role,
  reserved = false,
  description,
  lines = [],
}: {
  title: string
  role?: PrefixRoleRef | null
  reserved?: boolean
  description?: string
  lines?: readonly (string | null | undefined | false)[]
}) {
  return (
    <>
      <span className="flex items-center gap-1.5">
        <span className="font-mono font-medium">{title}</span>
        {role && (
          <ColorBadge name={role.name} color={role.color || undefined} />
        )}
        {reserved && <Badge variant="outline">Reserved</Badge>}
      </span>
      {description && <span className="max-w-80 truncate">{description}</span>}
      {lines.map((l) =>
        l ? (
          <span key={l} className="text-muted-foreground">
            {l}
          </span>
        ) : null
      )}
    </>
  )
}

/** Names written beside bands too narrow to hold them: where there is room
 * before the next band on the line, or before this one at its end. */
export function besideNames(
  bands: readonly { id: string; name: string; from: number; to: number }[],
  width: number
): { id: string; name: string; left: number }[] {
  const line = [...bands].sort((a, b) => a.from - b.from)
  const out: { id: string; name: string; left: number }[] = []
  let used = 0
  line.forEach((b, i) => {
    const w = textWidth(b.name, false) + BAND_PAD
    if (b.to - b.from < w) {
      const next = i + 1 < line.length ? line[i + 1].from : width
      if (b.to + w + 4 <= next) {
        out.push({ id: b.id, name: b.name, left: b.to + 4 })
        used = b.to + 4 + w
        return
      }
      if (b.from - w - 4 >= used)
        out.push({ id: b.id, name: b.name, left: b.from - w })
    }
    used = b.to
  })
  return out
}

/** One of them. */
export function BesideName({
  name,
  style,
}: {
  name: string
  style: CSSProperties
}) {
  return (
    <span
      aria-hidden
      data-slot="beside-name"
      className="pointer-events-none absolute flex items-center text-xs font-medium whitespace-nowrap"
      style={style}
    >
      <span className="rounded-[3px] bg-background/80 px-1">{name}</span>
    </span>
  )
}

/**
 * One block on a map. `width` is what it has in pixels: the name, then the
 * CIDR, then the description show as they fit, never cut; the tooltip has
 * them all.
 */
export function MapBand({
  name,
  cidr,
  description,
  width,
  oneLine = false,
  paint,
  tip,
  label,
  actions,
  className,
  style,
}: {
  name: string
  cidr?: string
  description?: string
  width: number
  /** Everything on one line, for a low band. */
  oneLine?: boolean
  paint: Paint
  tip: ReactNode
  /** The accessible name: what the tooltip says. */
  label: string
  actions: readonly MapAction[]
  className?: string
  style?: CSSProperties
}) {
  const pad = BAND_PAD
  const nameW = textWidth(name, false)
  const cidrW = cidr ? textWidth(cidr, true) : 0
  const showName = !!name && nameW + pad <= width
  const showCidr =
    !!cidr &&
    (oneLine
      ? (showName || !name) && (name ? nameW + 8 : 0) + cidrW + pad <= width
      : cidrW + pad <= width)
  const used = oneLine
    ? nameW + (showCidr ? cidrW + 8 : 0)
    : showName
      ? nameW
      : 0
  const showText =
    !!description && (showName || !name) && width - used - pad - 8 >= 72
  const face = (
    <span
      className={cn(
        "flex h-full min-w-0 justify-center overflow-hidden px-[7px] text-left text-xs leading-4 whitespace-nowrap",
        oneLine ? "items-center justify-start gap-2" : "flex-col"
      )}
    >
      {(showName || (showText && !oneLine)) && (
        <span className="flex min-w-0 items-baseline gap-2">
          {showName && <span className="font-medium">{name}</span>}
          {showText && !oneLine && (
            <span className="min-w-0 truncate text-[11px] opacity-85">
              {description}
            </span>
          )}
        </span>
      )}
      {showCidr && <span className="font-mono text-[11px]">{cidr}</span>}
      {showText && oneLine && (
        <span className="min-w-0 truncate text-[11px] opacity-85">
          {description}
        </span>
      )}
    </span>
  )
  const props = {
    "aria-label": label,
    "data-slot": "map-band",
    className: cn(
      "block overflow-hidden rounded-[4px] ring-1 ring-black/15 outline-none ring-inset focus-visible:ring-2 focus-visible:ring-ring dark:ring-white/20",
      actions.length ? "cursor-pointer hover:brightness-110" : "cursor-default",
      paint.className,
      className
    ),
    style: { ...paint.style, ...style },
  }
  const withTip = (trigger: ReactNode) => (
    <Tooltip>
      <TooltipTrigger asChild>{trigger}</TooltipTrigger>
      <TooltipContent
        variant="panel"
        className="max-w-none flex-col items-start gap-1 whitespace-nowrap"
      >
        {tip}
      </TooltipContent>
    </Tooltip>
  )
  if (!actions.length)
    return withTip(
      <span tabIndex={0} role="img" {...props}>
        {face}
      </span>
    )
  if (actions.length === 1) {
    const [only] = actions
    return withTip(
      only.to ? (
        <ActionLink action={only} {...props}>
          {face}
        </ActionLink>
      ) : (
        <button type="button" onClick={only.onSelect} {...props}>
          {face}
        </button>
      )
    )
  }
  return (
    <DropdownMenu>
      {withTip(
        <DropdownMenuTrigger asChild>
          <button type="button" {...props}>
            {face}
          </button>
        </DropdownMenuTrigger>
      )}
      <DropdownMenuContent
        align="start"
        className="max-h-(--radix-dropdown-menu-content-available-height) w-max min-w-44 overflow-y-auto"
      >
        <ActionItems actions={actions} />
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

const SWATCH =
  "relative h-3 w-5 overflow-hidden rounded-sm ring-1 ring-inset ring-border"

/** A fill and what it means. */
export function LegendSwatch({
  paint,
  children,
}: {
  paint: Paint
  children: ReactNode
}) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span className={cn(SWATCH, paint.className)} style={paint.style} />
      {children}
    </span>
  )
}

/** The roles on screen as their own pills, each once. */
export function RoleLegend({
  roles,
  sizes,
}: {
  roles: readonly PrefixRoleRef[]
  /** How much each has, by role id. */
  sizes?: Readonly<Record<string, string>>
}) {
  const seen = [...new Map(roles.map((r) => [r.id, r])).values()]
  return seen.map((r) => (
    <ColorBadge
      key={r.id}
      name={sizes?.[r.id] ? `${r.name} ${sizes[r.id]}` : r.name}
      color={r.color || undefined}
    />
  ))
}
