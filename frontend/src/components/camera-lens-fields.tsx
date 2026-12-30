import { Plus, X } from "lucide-react"

import { NEW_LENS } from "@/lib/camera-lenses"
import type { LensDraft } from "@/lib/camera-lenses"
import { Button } from "@/components/ui/button"
import { FormSection, FormText } from "@/components/forms"

const DEGREES: [keyof LensDraft, string][] = [
  ["fov_h", "Across (°)"],
  ["fov_v", "Up/down (°)"],
  ["fov_h_tele", "Across, zoomed"],
  ["fov_v_tele", "Up/down, zoomed"],
]

/** The lenses of a camera's device type: how wide each one sees. */
export function CameraLensFields({
  value,
  onChange,
  error,
}: {
  value: readonly LensDraft[]
  onChange: (next: LensDraft[]) => void
  error?: string
}) {
  const set = (i: number, patch: Partial<LensDraft>) =>
    onChange(value.map((l, k) => (k === i ? { ...l, ...patch } : l)))
  return (
    <FormSection title="Camera lenses" card>
      {value.map((lens, i) => (
        <div
          key={i}
          className="grid grid-cols-[repeat(5,minmax(0,1fr))_auto] items-end gap-2"
        >
          <FormText
            label="Lens"
            value={lens.name}
            placeholder={String(i + 1)}
            onChange={(name) => set(i, { name })}
          />
          {DEGREES.map(([key, label]) => (
            <FormText
              key={key}
              label={label}
              type="number"
              min={0.1}
              max={360}
              step={0.1}
              value={lens[key]}
              onChange={(v) => set(i, { [key]: v })}
            />
          ))}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`Remove lens ${lens.name || i + 1}`}
            onClick={() => onChange(value.filter((_, k) => k !== i))}
          >
            <X />
          </Button>
        </div>
      ))}
      {error && <p className="text-xs text-destructive">{error}</p>}
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="w-fit"
        onClick={() => onChange([...value, NEW_LENS])}
      >
        <Plus />
        Add lens
      </Button>
    </FormSection>
  )
}
