import { useState } from "react"
import { useQuery } from "@tanstack/react-query"

import type { TagOption } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import {
  Field,
  FormCheckbox,
  FormCombobox,
  FormSelect,
} from "@/components/forms"
import { PictureRows } from "@/components/cable-lay/picture-tip"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Input } from "@/components/ui/input"

import { LAY_ROWS, TAKES_ROWS } from "./lane-pictures"
import type { Lane, LaneKind, LaneLay } from "./tray-lanes"

const LAYS: { value: LaneLay; label: string }[] = [
  { value: "side", label: "Side by side" },
  { value: "round", label: "Round bundles" },
  { value: "loose", label: "Loose" },
]

const KINDS: { kind: LaneKind; label: string }[] = [
  { kind: "power", label: "Power" },
  { kind: "copper", label: "Copper" },
  { kind: "fiber", label: "Fiber" },
  { kind: "others", label: "All others" },
]

const SIZES = [7, 12, 19, 24, 37, 48]

/** A box whose value counts once it is left or Enter is pressed: one step
 * to undo, not one per key. */
export function LaneInput({
  label,
  value,
  onCommit,
  type = "text",
  min,
  max,
  placeholder,
  disabled,
  autoFocus,
}: {
  label: string
  value: string
  /** Answers what is wrong with it; then it isn't taken. */
  onCommit: (value: string) => string | undefined
  type?: "text" | "number"
  min?: number
  max?: number
  placeholder?: string
  disabled?: boolean
  autoFocus?: boolean
}) {
  const [text, setText] = useState(value)
  const [shown, setShown] = useState(value)
  const [error, setError] = useState<string>()
  if (shown !== value) {
    setShown(value)
    setText(value)
    setError(undefined)
  }
  const commit = () => {
    const next = text.trim()
    setError(next === value ? undefined : onCommit(next))
  }
  return (
    <Field label={label} error={error}>
      <Input
        type={type}
        value={text}
        min={min}
        max={max}
        maxLength={type === "text" ? 64 : undefined}
        placeholder={placeholder}
        disabled={disabled}
        autoFocus={autoFocus}
        onFocus={(e) => autoFocus && e.currentTarget.select()}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit()
        }}
      />
    </Field>
  )
}

/** What is wrong with a length typed in. */
export function lengthError(text: string, min: number, max: number) {
  const n = Number(text)
  return text !== "" && Number.isInteger(n) && n >= min && n <= max
    ? undefined
    : `${min} to ${max} mm.`
}

/** What a lane is on the whole run: its name, how its cables lie and which
 * cables go into it by themselves. */
export function LaneFields({
  lane,
  names,
  focusName,
  onPatch,
  onTakes,
}: {
  lane: Lane
  /** The other lanes' names. */
  names: readonly string[]
  /** Just added: its name is typed next. */
  focusName: boolean
  onPatch: (
    patch: Partial<Pick<Lane, "name" | "lay" | "tag" | "bundle_size">>
  ) => void
  onTakes: (kind: LaneKind, on: boolean) => void
}) {
  const tags = useQuery({
    queryKey: ["tags-picker"],
    queryFn: () => apiAll<TagOption>("/api/tags/"),
    staleTime: 10 * 60_000,
  })
  const sizes = SIZES.includes(lane.bundle_size)
    ? SIZES
    : [...SIZES, lane.bundle_size].sort((a, b) => a - b)
  return (
    <div className="grid gap-4">
      <div className="grid grid-cols-2 gap-4">
        <LaneInput
          label="Name"
          value={lane.name}
          autoFocus={focusName}
          onCommit={(name) => {
            const taken = names.some(
              (n) => n.toLowerCase() === name.toLowerCase()
            )
            if (!name) return "A lane has a name."
            if (taken) return "Another lane has this name."
            onPatch({ name })
          }}
        />
        <FormSelect
          label="Cables per bundle"
          value={String(lane.bundle_size)}
          disabled={lane.lay !== "round"}
          options={sizes.map((n) => ({ value: String(n), label: String(n) }))}
          onChange={(v) => v && onPatch({ bundle_size: Number(v) })}
        />
      </div>
      <Field
        label="Cables lie"
        info={<PictureRows rows={LAY_ROWS} />}
        infoSide="top"
        group
      >
        <SegmentedTabs
          label="Cables lie"
          items={LAYS}
          value={lane.lay}
          onValueChange={(lay) => lay !== lane.lay && onPatch({ lay })}
        />
      </Field>
      <div className="grid grid-cols-2 gap-4">
        <Field
          label="Cables that go here"
          infoSide="top"
          info={
            <PictureRows
              rows={TAKES_ROWS}
              note="Cables you moved by hand stay where you put them."
            />
          }
          group
        >
          <div className="grid grid-cols-2 gap-x-3 gap-y-2 pt-1">
            {KINDS.map(({ kind, label }) => (
              <FormCheckbox
                key={kind}
                label={<span className="whitespace-nowrap">{label}</span>}
                checked={lane.takes.includes(kind)}
                onChange={(on) => onTakes(kind, on)}
              />
            ))}
          </div>
        </Field>
        <FormCombobox
          label="Cables with the tag"
          value={lane.tag ?? null}
          noneLabel="No tag"
          placeholder="No tag"
          options={(tags.data?.results ?? []).map((t) => ({
            value: String(t.id),
            label: t.name,
            color: t.color,
            badge: true,
          }))}
          onChange={(tag) => onPatch({ tag })}
        />
      </div>
    </div>
  )
}
