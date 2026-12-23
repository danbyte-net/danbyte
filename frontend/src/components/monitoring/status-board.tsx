import { useRef, useState } from "react"
import { useNavigate } from "@tanstack/react-router"

import type { AddressState, MonitoringBoard } from "@/lib/api"
import { ipToBigInt } from "@/lib/prefix-tree"
import { cn } from "@/lib/utils"
import { TimeCell } from "@/components/cells/time-ago"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { AddressStateBadge, passesState } from "./address-state"
import { statusColor, useStatusLabels } from "./status-palette"

/** One small square. */
interface Square {
  /** Of the row it stands for; none for a free address. */
  id: string | null
  /** "10.0.0.17" or "10.0.3.0/24". */
  name: string
  state: AddressState | null
  dim?: boolean
  detail?: React.ReactNode
}

const COLUMNS = 16

/** A board that has squares. */
export type DrawnBoard = Exclude<MonitoringBoard, { kind: "none" }>

/**
 * A prefix as squares, one per address, in the place its last number gives
 * it: sixteen to a line, so .1 and .254 are always where they were. A larger
 * prefix has one per /24 or child prefix, with the worst state in it.
 */
export function StatusBoard({
  board,
  state,
  hot,
  onAddress,
  onBlock,
}: {
  board: DrawnBoard
  /** The table's filter: the others are dimmed. */
  state?: string
  /** The address whose row is under the pointer. */
  hot?: string | null
  onAddress: (id: string) => void
  /** A block without a prefix of its own. */
  onBlock: (cidr: string) => void
}) {
  const navigate = useNavigate()
  if (board.kind === "blocks")
    return (
      <Squares
        label="Blocks by status"
        squares={board.cells.map((c) => ({
          id: c.cidr,
          name: c.cidr,
          state: c.status,
          dim: !passesState(state, Object.keys(c.counts)),
          detail: <Counts counts={c.counts} />,
        }))}
        onSelect={(cidr) => {
          const id = board.cells.find((c) => c.cidr === cidr)?.id
          if (id)
            void navigate({
              to: "/prefixes/$id",
              params: { id },
              search: { tab: "monitoring" },
            })
          else onBlock(cidr)
        }}
      />
    )
  const known = new Map(board.cells.map((c) => [c[0], c]))
  const base = ipToBigInt(board.network.split("/")[0]) ?? 0n
  const v6 = board.network.includes(":")
  // A /24 to a board: a larger prefix has them beside each other.
  const boards = Array.from({ length: Math.ceil(board.size / 256) }, (_, n) =>
    Array.from({ length: Math.min(256, board.size) }, (__, i): Square => {
      const at = n * 256 + i
      const cell = known.get(at)
      const name = v6
        ? `…${(base + BigInt(at)).toString(16).slice(-4)}`
        : quad(base + BigInt(at))
      if (!cell) return { id: null, name, state: null, dim: !!state }
      const [, id, status, host, since, has] = cell
      return {
        id,
        name,
        state: status,
        dim: !passesState(state, has),
        detail: (
          <>
            {host && <span>{host}</span>}
            {since && (
              <span className="text-muted-foreground">
                since <TimeCell iso={since} />
              </span>
            )}
          </>
        ),
      }
    })
  )
  return (
    <div className="flex flex-wrap gap-4">
      {boards.map((squares, n) => (
        <Squares
          key={n}
          label={`Addresses by status${boards.length > 1 ? `, ${squares[0].name}/24` : ""}`}
          caption={
            boards.length > 1 ? squares[0].name.replace(/\.0$/, ".") : undefined
          }
          numbered={!v6 && squares.length > 64}
          squares={squares}
          hot={hot}
          onSelect={onAddress}
        />
      ))}
    </div>
  )
}

const quad = (n: bigint) =>
  [24n, 16n, 8n, 0n].map((s) => String((n >> s) & 255n)).join(".")

function Counts({ counts }: { counts: Partial<Record<AddressState, number>> }) {
  const entries = Object.entries(counts) as [AddressState, number][]
  if (!entries.length)
    return <span className="text-muted-foreground">No addresses</span>
  return (
    <span className="flex flex-wrap items-center gap-2">
      {entries.map(([s, n]) => (
        <span key={s} className="inline-flex items-center gap-1">
          <AddressStateBadge state={s} /> <span className="num">{n}</span>
        </span>
      ))}
    </span>
  )
}

/** The drawing: small squares in lines of sixteen, one tooltip for all, and
 * the arrow keys. */
function Squares({
  squares,
  label,
  caption,
  numbered,
  hot,
  onSelect,
}: {
  squares: Square[]
  label: string
  caption?: string
  /** The last number at every fourth line. */
  numbered?: boolean
  hot?: string | null
  onSelect: (id: string) => void
}) {
  const labels = useStatusLabels()
  const grid = useRef<HTMLDivElement>(null)
  const [at, setAt] = useState<number | null>(null)
  const [focus, setFocus] = useState(0)
  const columns = Math.min(COLUMNS, squares.length)
  const shown = at === null ? undefined : squares[at]
  const square = (n: number) =>
    grid.current?.querySelector<HTMLElement>(`[data-at="${n}"]`)

  const move = (e: React.KeyboardEvent) => {
    const by = {
      ArrowRight: 1,
      ArrowLeft: -1,
      ArrowDown: columns,
      ArrowUp: -columns,
    }[e.key]
    if (!by) return
    e.preventDefault()
    const next = focus + by
    if (next < 0 || next >= squares.length) return
    setFocus(next)
    square(next)?.focus()
  }
  const over = (e: React.SyntheticEvent) => {
    const n = (e.target as HTMLElement).dataset.at
    setAt(n === undefined ? null : Number(n))
  }
  return (
    <div className="flex gap-1.5">
      {numbered && (
        <div
          aria-hidden
          className="num flex flex-col justify-between text-right text-[10px] leading-none text-muted-foreground"
        >
          {Array.from({ length: Math.ceil(squares.length / 64) }, (_, n) => (
            <span key={n} className="h-[42px]">
              .{n * 64}
            </span>
          ))}
        </div>
      )}
      <div>
        {caption && (
          <div className="num mb-1 text-[10px] leading-none text-muted-foreground">
            {caption}
          </div>
        )}
        <Tooltip open={!!shown}>
          <div
            ref={grid}
            role="group"
            aria-label={label}
            className="relative grid gap-[2px]"
            style={{ gridTemplateColumns: `repeat(${columns}, 9px)` }}
            onPointerOver={over}
            onPointerLeave={() => setAt(null)}
            onFocus={over}
            onBlur={() => setAt(null)}
            onKeyDown={move}
          >
            {squares.map((s, n) => {
              const color =
                s.state &&
                s.state !== "not_monitored" &&
                s.state !== "excluded" &&
                s.state !== "flapping"
                  ? statusColor(s.state, labels)
                  : undefined
              return (
                <button
                  key={n}
                  type="button"
                  data-at={n}
                  tabIndex={n === focus ? 0 : -1}
                  aria-label={`${s.name}, ${s.state ? s.state.replace("_", " ") : "free"}`}
                  aria-disabled={!s.id || undefined}
                  onClick={() => s.id && onSelect(s.id)}
                  className={cn(
                    "size-[9px] rounded-[2px] focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                    s.id ? "cursor-pointer" : "cursor-default",
                    !s.state && "border border-border",
                    s.state === "not_monitored" &&
                      "border border-foreground/40",
                    s.state === "excluded" && "bg-muted-foreground/40",
                    s.dim && "opacity-20",
                    ((hot && s.id === hot) || at === n) &&
                      "ring-2 ring-foreground"
                  )}
                  style={{ background: color }}
                />
              )
            })}
            {/* One anchor under the pointer: a tooltip per square would be
                a thousand of them. */}
            {at !== null && (
              <TooltipTrigger asChild>
                <span
                  className="pointer-events-none absolute size-[9px]"
                  style={{
                    left: (at % columns) * 11,
                    top: Math.floor(at / columns) * 11,
                  }}
                />
              </TooltipTrigger>
            )}
          </div>
          {shown && (
            <TooltipContent variant="panel" side="bottom">
              <span className="flex flex-col gap-1">
                <span className="flex items-center gap-2">
                  <span className="font-mono">{shown.name}</span>
                  {shown.state ? (
                    <AddressStateBadge state={shown.state} />
                  ) : (
                    <span className="text-muted-foreground">
                      {shown.detail ? "" : "Free"}
                    </span>
                  )}
                </span>
                {shown.detail && (
                  <span className="flex items-center gap-2">
                    {shown.detail}
                  </span>
                )}
              </span>
            </TooltipContent>
          )}
        </Tooltip>
      </div>
    </div>
  )
}
