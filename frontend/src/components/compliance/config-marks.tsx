import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import type { ReactNode } from "react"
import { createPortal } from "react-dom"
import { useQuery } from "@tanstack/react-query"
import { Link, useSearch } from "@tanstack/react-router"
import { ChevronDown, ChevronUp } from "lucide-react"

import type { ComplianceSeverity, ConfigLine, ConfigMarkRule } from "@/lib/api"
import {
  setConfigMarksShown,
  useConfigMarksShown,
} from "@/lib/config-marks-pref"
import { useMe } from "@/lib/use-me"
import { asConfig } from "@/components/compliance/config-lines"
import {
  SEVERITY_LABEL,
  SEVERITY_RANK,
  SeverityBadge,
} from "@/components/compliance/compliance-shared"
import { configMarks } from "@/components/compliance/use-config-marks"
import type { ConfigOwner } from "@/components/compliance/use-config-marks"
import { IconTip } from "@/components/icon-tip"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** Lines of one list a tooltip or the summary shows. */
const FEW = 5

const TINT: Record<ComplianceSeverity, string> = {
  critical: "bg-red-500/10 shadow-[inset_2px_0_0_var(--color-red-500)]",
  warning: "bg-amber-500/10 shadow-[inset_2px_0_0_var(--color-amber-500)]",
  info: "bg-zinc-500/10 shadow-[inset_2px_0_0_var(--color-zinc-400)]",
}
const FOCUS =
  "outline-none focus:outline-1 focus:-outline-offset-1 focus:outline-ring/50 focus:outline-solid"

/** What one rule says of one line. */
export interface LineMark {
  rule: ConfigMarkRule
  /** Missing under this line; without it the line itself isn't allowed. */
  missing?: ConfigLine[]
}

/** What a viewer needs: line numbers with their classes, and where to go.
 * The viewer puts `data-mark` with the number on each of these lines. */
export interface MarkedLines {
  tints?: ReadonlyMap<number, string>
  reveal?: { line: number }
}

/** `{line: what the rules say of it}`, in the order of the lines. */
export function marksByLine(rules: ConfigMarkRule[]): Map<number, LineMark[]> {
  const out = new Map<number, LineMark[]>()
  const add = (n: number, mark: LineMark) =>
    out.set(n, [...(out.get(n) ?? []), mark])
  const worst = [...rules].sort(
    (a, b) => SEVERITY_RANK[b.severity] - SEVERITY_RANK[a.severity]
  )
  for (const rule of worst) {
    for (const n of rule.extra) add(n, { rule })
    for (const [n, which] of rule.under)
      add(n, { rule, missing: which.map((i) => rule.texts[i]) })
  }
  return new Map([...out].sort(([a], [b]) => a - b))
}

function count(n: number, one: string) {
  return `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`
}

/** "3 lines break 2 rules". */
export function summaryOf(
  rules: ConfigMarkRule[],
  byLine: Map<number, LineMark[]>
): string {
  if (!byLine.size)
    return `${count(rules.length, "rule")} ${rules.length === 1 ? "fails" : "fail"}`
  const broken = new Set([...byLine.values()].flat().map((m) => m.rule.id)).size
  return `${count(byLine.size, "line")} ${byLine.size === 1 ? "breaks" : "break"} ${count(broken, "rule")}`
}

/** A configuration with the lines that break a rule marked, and one quiet line
 * above it. Marks are drawn only when this very text is the one that was
 * checked: the server gives both an id. */
export function MarkedConfig({
  type,
  id,
  textId,
  newest,
  source,
  children,
}: {
  type: ConfigOwner
  id: string
  /** The id the server gave with the text. */
  textId: string | undefined
  /** The newest text of its source, not one from its history. */
  newest: boolean
  source: "oxidized" | "report" | "stored" | null
  children: (marked: MarkedLines) => ReactNode
}) {
  const { canDo } = useMe()
  const q = useQuery({
    ...configMarks(type, id),
    enabled: canDo("compliancerule", "view"),
    // The check comes a little after a new configuration.
    refetchInterval: (query) => {
      const d = query.state.data
      return d && newest && d.source === source && d.text_id !== textId
        ? 20_000
        : false
    },
  })
  const shown = useConfigMarksShown()
  const checked = !!textId && q.data?.text_id === textId
  const rules = checked ? q.data!.rules : null
  const byLine = useMemo(() => marksByLine(rules ?? []), [rules])
  const lines = useMemo(() => [...byLine.keys()], [byLine])
  const [reveal, setReveal] = useState<{ line: number }>()

  // A link to a line: once, and only in the text its number is of.
  const search = useSearch({ strict: false })
  const line = typeof search.line === "number" ? search.line : undefined
  const [arrived, setArrived] = useState<number>()
  if (
    line &&
    line !== arrived &&
    newest &&
    source === q.data?.source &&
    byLine.has(line)
  ) {
    setArrived(line)
    setReveal({ line })
  }
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (arrived) root.current?.scrollIntoView({ block: "start" })
  }, [arrived])
  const tints = useMemo(
    () =>
      byLine.size && (shown || arrived)
        ? new Map(
            [...byLine]
              // The line somebody came for is marked in any case.
              .filter(([n]) => shown || n === arrived)
              .map(([n, marks]) => [
                n,
                `${TINT[marks[0].rule.severity]} ${FOCUS}`,
              ])
          )
        : undefined,
    [byLine, shown, arrived]
  )
  const box = useRef<HTMLDivElement>(null)

  const at = reveal ? lines.indexOf(reveal.line) : -1
  const step = (by: number) => {
    const next = at < 0 ? (by > 0 ? 0 : lines.length - 1) : at + by
    setReveal({ line: lines[(next + lines.length) % lines.length] })
  }

  let bar: ReactNode = null
  if (q.data && !checked) {
    if (newest && q.data.source === source)
      bar = <Quiet>{q.data.why || "Not checked yet"}</Quiet>
  } else if (rules?.length) {
    const top = rules.filter((r) => r.top.length)
    bar = (
      <div className="space-y-2">
        <div className="flex min-h-8 flex-wrap items-center gap-2 text-[13px]">
          <span className="font-medium whitespace-nowrap">
            {summaryOf(rules, byLine)}
          </span>
          {shown && lines.length > 0 && (
            <>
              <Step label="Previous line" onClick={() => step(-1)}>
                <ChevronUp className="size-4" />
              </Step>
              <Step label="Next line" onClick={() => step(1)}>
                <ChevronDown className="size-4" />
              </Step>
              <span
                aria-live="polite"
                className="text-xs whitespace-nowrap text-muted-foreground tabular-nums"
              >
                {at >= 0 && `${at + 1} of ${lines.length}`}
              </span>
            </>
          )}
          {rules.some((r) => r.more) && (
            <span className="text-xs text-muted-foreground">
              Only the first 1,000 lines of a rule are marked
            </span>
          )}
          {q.data!.unknown > 0 && <NotKnown n={q.data!.unknown} />}
          {lines.length > 0 && (
            <label className="ml-auto flex items-center gap-2 text-xs whitespace-nowrap text-muted-foreground">
              Mark lines
              <Switch
                size="sm"
                checked={shown}
                onCheckedChange={setConfigMarksShown}
              />
            </label>
          )}
        </div>
        {top.length > 0 && (
          <ul className="space-y-1 text-xs" aria-label="Missing lines">
            {top.map((r) => (
              <li key={r.id} className="flex items-baseline gap-2">
                <span className="text-muted-foreground">Missing</span>
                <Missing lines={r.top.map((i) => r.texts[i])} />
                <RuleName rule={r} />
              </li>
            ))}
          </ul>
        )}
      </div>
    )
  } else if (checked && q.data!.unknown > 0) {
    bar = <NotKnown n={q.data!.unknown} alone />
  }

  return (
    <div ref={root} className="scroll-mt-4 space-y-2">
      {bar}
      <div ref={box}>
        {children({ tints, reveal: tints ? reveal : undefined })}
      </div>
      {tints && <MarkTip box={box} byLine={byLine} />}
    </div>
  )
}

function Quiet({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-center gap-2 text-xs text-muted-foreground">
      Configuration rules <Badge variant="outline">{children}</Badge>
    </p>
  )
}

function NotKnown({ n, alone }: { n: number; alone?: boolean }) {
  const text = alone ? `${n} not known` : `${count(n, "rule")} not known`
  return alone ? <Quiet>{text}</Quiet> : <Badge variant="outline">{text}</Badge>
}

function Step({
  label,
  onClick,
  children,
}: {
  label: string
  onClick: () => void
  children: ReactNode
}) {
  return (
    <IconTip label={label}>
      <Button
        type="button"
        size="icon-sm"
        variant="outline"
        aria-label={label}
        onClick={onClick}
      >
        {children}
      </Button>
    </IconTip>
  )
}

function RuleName({ rule }: { rule: ConfigMarkRule }) {
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5">
      <SeverityBadge severity={rule.severity} />
      <Link
        to="/compliance-rules/$id"
        params={{ id: rule.id }}
        className="link truncate"
      >
        {rule.name}
      </Link>
    </span>
  )
}

function Missing({ lines }: { lines: ConfigLine[] }) {
  const rows = asConfig(lines)
  return (
    <span className="min-w-0 font-mono break-all whitespace-pre-wrap">
      {rows
        .slice(0, FEW)
        .map((r) => r.text)
        .join("\n")}
      {rows.length > FEW && (
        <span className="block font-sans text-muted-foreground">
          and {rows.length - FEW} more
        </span>
      )}
    </span>
  )
}

/** The tooltip of whichever marked line has the pointer or the focus. One for
 * all of them: a viewer draws its lines itself and may have thousands. */
function MarkTip({
  box,
  byLine,
}: {
  box: React.RefObject<HTMLDivElement | null>
  byLine: Map<number, LineMark[]>
}) {
  const [open, setOpen] = useState<{ el: HTMLElement; n: number } | null>(null)
  const content = useRef<HTMLDivElement>(null)
  const timer = useRef(0)
  const later = useCallback((then: () => void, ms: number) => {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(then, ms)
  }, [])
  const keep = () => window.clearTimeout(timer.current)

  useEffect(() => {
    const el = box.current
    if (!el) return
    const lineOf = (t: EventTarget | null) =>
      t instanceof Element ? t.closest<HTMLElement>("[data-mark]") : null
    const show = (line: HTMLElement) =>
      setOpen({ el: line, n: Number(line.dataset.mark) })
    const inTip = (t: EventTarget | null) =>
      t instanceof Node && !!content.current?.contains(t)
    const over = (e: PointerEvent) => {
      const line = lineOf(e.target)
      if (line) later(() => show(line), 150)
    }
    const out = (e: PointerEvent) => {
      if (!lineOf(e.target) || lineOf(e.relatedTarget)) return
      // Time to get from the line to the links in the tooltip.
      later(() => setOpen(null), 200)
    }
    const focus = (e: FocusEvent) => {
      const line = lineOf(e.target)
      if (!line) return
      keep()
      show(line)
    }
    const blur = (e: FocusEvent) => {
      if (lineOf(e.target) && !inTip(e.relatedTarget)) setOpen(null)
    }
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Enter" || !lineOf(e.target)) return
      const link = content.current?.querySelector("a")
      if (!link) return
      e.preventDefault()
      link.focus()
    }
    const scroll = () => {
      keep()
      setOpen(null)
    }
    el.addEventListener("pointerover", over)
    el.addEventListener("pointerout", out)
    el.addEventListener("focusin", focus)
    el.addEventListener("focusout", blur)
    el.addEventListener("keydown", key)
    window.addEventListener("scroll", scroll, true)
    return () => {
      keep()
      el.removeEventListener("pointerover", over)
      el.removeEventListener("pointerout", out)
      el.removeEventListener("focusin", focus)
      el.removeEventListener("focusout", blur)
      el.removeEventListener("keydown", key)
      window.removeEventListener("scroll", scroll, true)
    }
  }, [box, later])

  const marks = open && byLine.get(open.n)
  if (!open || !marks || !open.el.isConnected) return null
  const line = open.el.getBoundingClientRect()
  // Beside the text, where it hides none of the lines around it.
  const text = Math.max(
    ...[
      open.el.previousElementSibling,
      open.el,
      open.el.nextElementSibling,
    ].map((el) => {
      if (!el) return 0
      const range = document.createRange()
      range.selectNodeContents(el)
      return range.getBoundingClientRect().right
    })
  )
  const edge = box.current?.getBoundingClientRect().right ?? line.right
  const left = Math.min(text, edge)
  return createPortal(
    <Tooltip
      key={open.n}
      open
      onOpenChange={(o) => {
        if (o) return
        if (content.current?.contains(document.activeElement)) open.el.focus()
        setOpen(null)
      }}
    >
      <TooltipTrigger asChild>
        <span
          aria-hidden
          className="pointer-events-none fixed"
          style={{ left, top: line.top, width: 1, height: line.height }}
        />
      </TooltipTrigger>
      <TooltipContent
        ref={content}
        variant="panel"
        side="right"
        aria-label={marks.map(spoken).join(". ")}
        className="flex max-w-md flex-col items-start gap-2"
        onPointerEnter={keep}
        onPointerLeave={() => later(() => setOpen(null), 200)}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget)) setOpen(null)
        }}
      >
        {marks.map((m) => (
          <div
            key={`${m.rule.id}${m.missing ? "-" : "+"}`}
            className="max-w-full space-y-1"
          >
            <RuleName rule={m.rule} />
            {m.missing ? (
              <p className="flex items-baseline gap-2">
                <span className="text-muted-foreground">Missing</span>
                <Missing lines={m.missing} />
              </p>
            ) : (
              <p className="text-muted-foreground">Not allowed</p>
            )}
          </div>
        ))}
      </TooltipContent>
    </Tooltip>,
    document.body
  )
}

function spoken({ rule, missing }: LineMark): string {
  const what = missing
    ? `Missing ${missing.map((l) => l.line).join(", ")}`
    : "Not allowed"
  return `${rule.name}, ${SEVERITY_LABEL[rule.severity]}: ${what}`
}
