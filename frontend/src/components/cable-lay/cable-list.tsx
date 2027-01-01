import { memo } from "react"

import { Checkbox } from "@/components/ui/checkbox"
import { TruncatedText } from "@/components/ui/truncated-text"
import { cn } from "@/lib/utils"

import { bundleName } from "./places"
import type { CableFace } from "./places"

export interface ListCable extends CableFace {
  /** Where it goes, in a few words. */
  ends: string
  byHand: boolean
}

export interface CableGroup {
  key: string
  /** The bundle these are in, or none. */
  bundle: { number: number; name: string } | null
  cables: readonly ListCable[]
  /** Said before the bundle's name: where these leave. */
  place?: string
}

/** The cables of one section, by bundle, to tick for a move. A bundle's
 * name is changed where it stands. */
export function CableList({
  groups,
  picked,
  hot,
  readOnly = false,
  empty,
  onPick,
  onHot,
  onRename,
}: {
  groups: readonly CableGroup[]
  picked: ReadonlySet<string>
  hot: string | null
  readOnly?: boolean
  empty: string
  onPick: (ids: readonly string[], on: boolean) => void
  onHot: (cable: string | null) => void
  onRename?: (bundle: number, name: string, group: string) => void
}) {
  return (
    <div
      className="max-h-72 overflow-y-auto overscroll-contain rounded-md border border-border"
      onPointerLeave={() => onHot(null)}
    >
      {groups.every((g) => !g.cables.length) && (
        <p className="px-3 py-2.5 text-[13px] text-muted-foreground">{empty}</p>
      )}
      {groups.map((g) => {
        const ids = g.cables.filter((c) => !c.hidden).map((c) => c.id)
        const on = ids.filter((id) => picked.has(id)).length
        return (
          <section
            key={g.key}
            aria-label={g.bundle ? bundleName(g.bundle) : undefined}
          >
            {!g.bundle && g.place && g.cables.length > 0 && (
              <p className="sticky top-0 z-10 flex h-8 items-center border-b border-border bg-muted px-3 text-xs font-medium">
                {g.place}
              </p>
            )}
            {g.bundle && (
              <div className="sticky top-0 z-10 flex h-8 items-center gap-2.5 border-b border-border bg-muted px-3">
                {!readOnly && (
                  <Checkbox
                    aria-label={`Choose ${bundleName(g.bundle)}`}
                    checked={
                      on === 0
                        ? false
                        : on === ids.length
                          ? true
                          : "indeterminate"
                    }
                    disabled={!ids.length}
                    onCheckedChange={(v) => onPick(ids, v === true)}
                  />
                )}
                {g.place && (
                  <span className="shrink-0 text-xs font-medium">
                    {g.place}
                  </span>
                )}
                <BundleName
                  key={g.bundle.name}
                  bundle={g.bundle}
                  onRename={
                    readOnly || !onRename
                      ? undefined
                      : (n, name) => onRename(n, name, g.key)
                  }
                />
                <span className="num ml-auto shrink-0 text-xs text-muted-foreground">
                  {g.cables.length}
                </span>
              </div>
            )}
            {g.cables.map((c) => (
              <CableRow
                key={c.id}
                cable={c}
                picked={picked.has(c.id)}
                hot={hot === c.id}
                readOnly={readOnly}
                onPick={onPick}
                onHot={onHot}
              />
            ))}
          </section>
        )
      })}
    </div>
  )
}

function BundleName({
  bundle,
  onRename,
}: {
  bundle: { number: number; name: string }
  onRename?: (bundle: number, name: string) => void
}) {
  if (!onRename)
    return (
      <span className="truncate text-xs font-medium">{bundleName(bundle)}</span>
    )
  return (
    <input
      aria-label={`Name of bundle ${bundle.number}`}
      defaultValue={bundle.name}
      placeholder={`Bundle ${bundle.number}`}
      maxLength={64}
      className="h-6 min-w-0 flex-1 rounded-sm bg-transparent px-1 text-xs font-medium outline-none placeholder:text-foreground hover:bg-background focus:bg-background focus:ring-1 focus:ring-ring"
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur()
        if (e.key === "Escape") {
          e.stopPropagation()
          e.preventDefault()
          e.currentTarget.value = bundle.name
          e.currentTarget.blur()
        }
      }}
      onBlur={(e) => {
        const name = e.currentTarget.value.trim()
        if (name !== bundle.name) onRename(bundle.number, name)
      }}
    />
  )
}

const CableRow = memo(function CableRow({
  cable,
  picked,
  hot,
  readOnly,
  onPick,
  onHot,
}: {
  cable: ListCable
  picked: boolean
  hot: boolean
  readOnly: boolean
  onPick: (ids: readonly string[], on: boolean) => void
  onHot: (cable: string | null) => void
}) {
  return (
    <label
      data-cable-row={cable.id}
      className={cn(
        "flex h-8 items-center gap-2.5 border-b border-border px-3 text-[13px] [contain-intrinsic-size:auto_2rem] [content-visibility:auto] last:border-b-0",
        !readOnly && !cable.hidden && "cursor-pointer",
        (hot || picked) && "bg-muted/60"
      )}
      onPointerEnter={() => onHot(cable.id)}
    >
      {!readOnly && (
        <Checkbox
          checked={picked}
          disabled={cable.hidden}
          onCheckedChange={(v) => onPick([cable.id], v === true)}
        />
      )}
      <span
        aria-hidden
        className="h-1.5 w-4 shrink-0 rounded-sm dark:ring-1 dark:ring-white/40"
        style={{ background: cable.color }}
      />
      {cable.hidden ? (
        <span className="text-muted-foreground">Cable you may not view</span>
      ) : (
        <>
          <span className="shrink-0 font-medium whitespace-nowrap">
            {cable.label}
          </span>
          <TruncatedText
            title={cable.ends}
            className="min-w-0 flex-1 text-muted-foreground"
          >
            {cable.ends}
          </TruncatedText>
          {cable.byHand && (
            <span className="shrink-0 text-xs whitespace-nowrap text-muted-foreground">
              By hand
            </span>
          )}
        </>
      )}
    </label>
  )
})
