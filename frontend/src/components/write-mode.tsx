import type { ChangeSet, WriteMode } from "@/lib/api"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Label } from "@/components/ui/label"
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group"

// What an API token, a script or an assistant may write
// (docs/features/change-sets.md#propose-only).

export const WRITE_MODES: { value: WriteMode; label: string; says: string }[] =
  [
    {
      value: "full",
      label: "Write live",
      says: "Changes are saved right away, as if you made them.",
    },
    {
      value: "propose",
      label: "Propose only",
      says: "Changes go into a change set. A person reviews and merges them.",
    },
    {
      value: "read",
      label: "Read only",
      says: "Every change is refused.",
    },
  ]

const RANK: Record<WriteMode, number> = { read: 0, propose: 1, full: 2 }

export const allows = (most: WriteMode, mode: WriteMode) =>
  RANK[mode] <= RANK[most]

export const lowestMode = (a: WriteMode, b: WriteMode) =>
  RANK[a] <= RANK[b] ? a : b

export function WriteModeBadge({ mode }: { mode: WriteMode }) {
  return (
    <Badge
      variant={
        mode === "full" ? "warning" : mode === "propose" ? "info" : "secondary"
      }
    >
      {WRITE_MODES.find((m) => m.value === mode)?.label}
    </Badge>
  )
}

/** The three choices, a line each. What the tenant does not allow is off. */
export function WriteModeChoice({
  value,
  onChange,
  most = "full",
  label,
}: {
  value: WriteMode
  onChange: (v: WriteMode) => void
  most?: WriteMode
  label: string
}) {
  return (
    <RadioGroup
      aria-label={label}
      value={value}
      onValueChange={(v) => onChange(v as WriteMode)}
      className="gap-2.5"
    >
      {WRITE_MODES.map((m) => {
        const off = !allows(most, m.value)
        return (
          <Label
            key={m.value}
            className={cn(
              "flex items-start gap-2 font-normal",
              off && "text-muted-foreground"
            )}
          >
            <RadioGroupItem value={m.value} disabled={off} className="mt-0.5" />
            <span className="grid gap-0.5">
              <span className="text-[13px] font-medium">{m.label}</span>
              <span className="text-xs text-muted-foreground">
                {off ? "Not allowed in this tenant." : m.says}
              </span>
            </span>
          </Label>
        )
      })}
    </RadioGroup>
  )
}

const KIND = { token: "API token", script: "script", assistant: "" } as const

/** "the API token backup-sync", "the script Nightly names", "the assistant". */
export function proposerText(p: NonNullable<ChangeSet["proposer"]>): string {
  return p.kind === "assistant"
    ? "the assistant"
    : `the ${KIND[p.kind]} ${p.name}`
}
