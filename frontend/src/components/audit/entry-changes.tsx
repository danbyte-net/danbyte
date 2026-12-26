import { useState } from "react"
import { ChevronRight } from "lucide-react"

import type { ChangeAction, ChangeLogEntry, FieldChange } from "@/lib/api"
import { DIFF_NEW, DIFF_OLD } from "@/components/diff-value"

// What one change-log entry says, for the per-object history, the global
// change log and an entry's own page.

export const ACTION_VARIANT: Record<
  ChangeAction,
  "success" | "warning" | "destructive" | "secondary"
> = {
  create: "success",
  update: "warning",
  delete: "destructive",
  reveal: "warning",
  connect: "secondary",
  disconnect: "secondary",
  provision: "secondary",
}

const PAIR = ["old", "new", "old_hidden", "new_hidden", "changed_keys"]

/** The fields with a before and after. An event (a secret shown, a terminal
 * opened) stores plain values; those arrive as `facts`. */
export function diffEntries(e: ChangeLogEntry): [string, FieldChange][] {
  return Object.entries(e.changes).filter(
    ([, c]: [string, unknown]) =>
      typeof c === "object" && c !== null && PAIR.some((k) => k in c)
  )
}

/** An entry as lines of plain text, for a CSV cell and the search box. */
export function entryLines(e: ChangeLogEntry): string[] {
  return [
    ...(e.facts ?? []).map((f) => `${f.label}: ${f.value}`),
    ...diffEntries(e).map(([f, c]) => `${f}: ${diffText(c)}`),
  ]
}

/** The facts first, then the field-level diff, revealed in place. */
export function ChangesCell({ e }: { e: ChangeLogEntry }) {
  const [open, setOpen] = useState(false)
  const fields = diffEntries(e)
  const facts = e.facts ?? []
  if (!fields.length && !facts.length && !e.cause)
    return <span className="text-muted-foreground">-</span>
  return (
    // A long reason wraps, so that the table does not scroll sideways for it.
    <div className="min-w-64 space-y-1.5 whitespace-normal">
      {/* Why a derived write happened ("Requirement 'WMS to Broker': …"). */}
      {e.cause && (
        <div className="text-xs text-muted-foreground">{e.cause}</div>
      )}
      {facts.length > 0 && (
        <dl className="flex flex-wrap gap-x-4 gap-y-0.5">
          {facts.map((f) => (
            <div key={f.key} className="flex gap-1.5">
              <dt className="whitespace-nowrap text-muted-foreground">
                {f.label}
              </dt>
              <dd className="break-all">{f.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {fields.length > 0 && (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground"
        >
          <ChevronRight
            className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-90" : ""}`}
          />
          {fields.length} field{fields.length === 1 ? "" : "s"}
        </button>
      )}
      {open && (
        // Values can be whole JSON blobs; wrap them and cap the columns so a
        // long one can't push the diff past the container (#83). Anything
        // still too wide scrolls inside its own box, never the page.
        <div className="max-w-full overflow-x-auto">
          <table className="text-xs">
            <tbody>
              {fields.map(([f, c]) => (
                <tr key={f}>
                  <td className="py-0.5 pr-4 align-top font-mono break-all text-muted-foreground">
                    {f}
                  </td>
                  <td
                    className={`max-w-[22rem] py-0.5 pr-2 align-top font-mono break-all whitespace-pre-wrap ${DIFF_OLD}`}
                  >
                    <FieldVal
                      value={c.old}
                      label={c.old_label}
                      hidden={c.old_hidden}
                    />
                  </td>
                  <td className="py-0.5 pr-2 align-top text-muted-foreground">
                    →
                  </td>
                  <td
                    className={`max-w-[22rem] py-0.5 align-top font-mono break-all whitespace-pre-wrap ${DIFF_NEW}`}
                  >
                    <FieldVal
                      value={c.new}
                      label={c.new_label}
                      hidden={c.new_hidden}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

/** FK fields carry a server-resolved label (e.g. the VLAN name); show it with
 * the raw UUID kept muted beside it. */
function FieldVal({
  value,
  label,
  hidden,
}: {
  value: unknown
  label?: string
  hidden?: boolean
}) {
  // A related row the caller may not view: the server sends neither its
  // name nor its id.
  if (hidden) return <span className="text-muted-foreground">hidden</span>
  if (label) {
    return (
      <span>
        {label} <span className="text-muted-foreground/60">({fmt(value)})</span>
      </span>
    )
  }
  // A list of lines - a cabinet's rails before and after, one per rail -
  // reads one per line rather than as a JSON array.
  if (isLines(value))
    return (
      <>
        {value.map((line, i) => (
          <span key={i} className="block">
            {line}
          </span>
        ))}
      </>
    )
  return <>{fmt(value)}</>
}

const isLines = (v: unknown): v is string[] =>
  Array.isArray(v) && v.length > 0 && v.every((x) => typeof x === "string")

function fmt(v: unknown): string {
  if (v === null || v === undefined || v === "") return "∅"
  if (typeof v === "object") return JSON.stringify(v)
  return String(v)
}

function diffText(c: FieldChange): string {
  const old = c.old_hidden ? "hidden" : (c.old_label ?? fmt(c.old))
  const next = c.new_hidden ? "hidden" : (c.new_label ?? fmt(c.new))
  return `${old} → ${next}`
}
