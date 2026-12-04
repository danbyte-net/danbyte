import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { cn } from "@/lib/utils"

import { HIGHLIGHT_OPTIONS } from "./highlight"
import type { Highlight } from "./highlight"

/** Which language a text is coloured as: `auto` (the file name and a look
 * at the text, showing what it found) or one picked by hand. */
export function LanguagePicker({
  value,
  detected,
  onChange,
  className,
  options = HIGHLIGHT_OPTIONS,
}: {
  value: Highlight | "auto"
  /** What `auto` resolves to, named in its entry. */
  detected?: Highlight
  onChange: (v: Highlight | "auto") => void
  className?: string
  /** The languages offered; all of them by default. */
  options?: { value: Highlight; label: string }[]
}) {
  const found = options.find((o) => o.value === detected)?.label
  return (
    <Select
      value={value}
      onValueChange={(v) => onChange(v as Highlight | "auto")}
    >
      <SelectTrigger
        aria-label="Language"
        size="sm"
        className={cn("h-8 w-44 text-[13px]", className)}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="auto">
          {found ? `Auto · ${found}` : "Auto"}
        </SelectItem>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
