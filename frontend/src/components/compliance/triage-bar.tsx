import { useState } from "react"
import type { ReactElement } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { ChevronDown, X } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { ComplianceViolation } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { Button } from "@/components/ui/button"
import { DatePicker } from "@/components/ui/date-picker"
import { Input } from "@/components/ui/input"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"

import { CONFIG_DRIFT_RULE_ID, invalidateCompliance } from "./compliance-shared"

type TriageAction = "acknowledge" | "snooze" | "clear"

const DAY = 24 * 60 * 60 * 1000
type Preset = { label: string; days: number }
const SNOOZE_PRESETS: Preset[] = [
  { label: "1 day", days: 1 },
  { label: "7 days", days: 7 },
  { label: "30 days", days: 30 },
]
const ACKNOWLEDGE_PRESETS: Preset[] = [
  { label: "30 days", days: 30 },
  { label: "90 days", days: 90 },
  { label: "1 year", days: 365 },
]

/** The local midnight starting `iso` (YYYY-MM-DD) - "snooze until the 3rd". */
export function startOfDay(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number)
  return new Date(y, m - 1, d)
}

/** `YYYY-MM-DD` of the local day `d` falls on. */
export function localIsoDate(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0")
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** An end date: a few presets or a picked day. */
function UntilPopover({
  presets,
  submit,
  pending,
  onPick,
  align,
  children,
}: {
  presets: Preset[]
  submit: string
  pending: boolean
  onPick: (until: Date) => void
  align: "center" | "end"
  children: ReactElement
}) {
  const [open, setOpen] = useState(false)
  const [date, setDate] = useState("")
  const today = localIsoDate(new Date())
  const pick = (until: Date) => {
    setOpen(false)
    onPick(until)
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>{children}</PopoverTrigger>
      <PopoverContent className="w-72 space-y-3" align={align}>
        <div className="flex gap-1">
          {presets.map((p) => (
            <Button
              key={p.days}
              size="sm"
              variant="outline"
              className="h-7 flex-1 px-2"
              disabled={pending}
              onClick={() => pick(new Date(Date.now() + p.days * DAY))}
            >
              {p.label}
            </Button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          <DatePicker
            value={date}
            onChange={setDate}
            min={today}
            className="flex-1"
          />
          <Button
            size="sm"
            className="h-8"
            disabled={pending || !date || date <= today}
            onClick={() => pick(startOfDay(date))}
          >
            {submit}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/**
 * The floating bar over ticked violations: acknowledge, for good or until a
 * date, snooze until a time, or clear back to open. Config drift is the IaC runner's to clear, so its
 * rows are left out of the request.
 */
export function TriageBar({
  selected,
  onDone,
}: {
  selected: ComplianceViolation[]
  onDone: () => void
}) {
  const qc = useQueryClient()
  const [note, setNote] = useState("")
  const items = selected
    .filter((v) => v.rule_id !== CONFIG_DRIFT_RULE_ID)
    .map((v) => ({ rule_id: v.rule_id, object_id: v.object_id }))
  const anyTriaged = selected.some((v) => v.state && v.state !== "open")

  const m = useMutation({
    mutationFn: (body: { action: TriageAction; until?: string }) =>
      api<{ updated: number }>("/api/compliance/triage/", {
        method: "POST",
        body: JSON.stringify({ ...body, items, note: note.trim() }),
      }),
    onSuccess: (d, body) => {
      const verb =
        body.action === "acknowledge"
          ? "Acknowledged"
          : body.action === "snooze"
            ? "Snoozed"
            : "Cleared"
      toast.success(
        `${verb} ${d.updated} violation${d.updated === 1 ? "" : "s"}`
      )
      setNote("")
      invalidateCompliance(qc)
      onDone()
    },
    onError: (err) => apiErrorToast(err),
  })

  if (selected.length === 0) return null
  const pending = m.isPending
  const run = (action: TriageAction, until?: Date) =>
    m.mutate({ action, until: until?.toISOString() })
  const idle = pending || items.length === 0

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-4 z-40 flex justify-center px-4">
      <div className="pointer-events-auto flex max-w-full flex-wrap items-center gap-2 rounded-lg border border-border bg-popover px-2 py-1.5 text-popover-foreground shadow-lg">
        <span className="pl-2 text-xs font-medium whitespace-nowrap text-foreground">
          {selected.length} selected
        </span>
        <span className="h-4 w-px bg-border" />
        <Input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Note…"
          aria-label="Note"
          maxLength={255}
          className="h-7 w-36 text-xs sm:w-48"
        />
        <div className="flex">
          <Button
            writes="POST /api/compliance/triage/"
            size="sm"
            variant="ghost"
            className="h-7 rounded-r-none px-2"
            disabled={idle}
            onClick={() => run("acknowledge")}
          >
            {pending && m.variables.action === "acknowledge"
              ? "Acknowledging…"
              : "Acknowledge"}
          </Button>
          <UntilPopover
            presets={ACKNOWLEDGE_PRESETS}
            submit="Acknowledge"
            pending={pending}
            onPick={(until) => run("acknowledge", until)}
            align="end"
          >
            <Button
              size="sm"
              variant="ghost"
              className="h-7 w-6 rounded-l-none p-0"
              aria-label="Acknowledge until…"
              disabled={idle}
            >
              <ChevronDown className="h-3 w-3" />
            </Button>
          </UntilPopover>
        </div>
        <UntilPopover
          presets={SNOOZE_PRESETS}
          submit="Snooze"
          pending={pending}
          onPick={(until) => run("snooze", until)}
          align="center"
        >
          <Button
            size="sm"
            variant="ghost"
            className="h-7 px-2"
            disabled={idle}
          >
            {pending && m.variables.action === "snooze"
              ? "Snoozing…"
              : "Snooze until…"}
          </Button>
        </UntilPopover>
        {anyTriaged && (
          <Button
            writes="POST /api/compliance/triage/"
            size="sm"
            variant="ghost"
            className="h-7 px-2"
            disabled={pending || items.length === 0}
            onClick={() => run("clear")}
          >
            {pending && m.variables.action === "clear"
              ? "Reopening…"
              : "Reopen"}
          </Button>
        )}
        <Button
          size="sm"
          variant="ghost"
          className="h-7 w-7 p-0"
          onClick={onDone}
          aria-label="Clear selection"
        >
          <X className="h-3 w-3" />
        </Button>
      </div>
    </div>
  )
}
