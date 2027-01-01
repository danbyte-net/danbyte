import type { ReactNode } from "react"

import { InfoTip } from "@/components/ui/info-tip"

export interface PictureRow {
  label: string
  text: ReactNode
  picture: ReactNode
}

interface Props {
  rows: readonly PictureRow[]
  /** What holds for all of them. */
  note?: ReactNode
}

/** Each choice as a small picture with a line of text, for behind an (i). */
export function PictureRows({ rows, note }: Props) {
  return (
    <div className="grid w-80 gap-3">
      {rows.map((r) => (
        <div key={r.label} className="flex items-center gap-3">
          {r.picture}
          <div className="min-w-0">
            <p className="font-medium text-foreground">{r.label}</p>
            <p>{r.text}</p>
          </div>
        </div>
      ))}
      {note && <p className="border-t border-border pt-2">{note}</p>}
    </div>
  )
}

/** The (i) with them, where there is no field to hang it on. */
export const PictureTip = (props: Props) => (
  <InfoTip>
    <PictureRows {...props} />
  </InfoTip>
)
