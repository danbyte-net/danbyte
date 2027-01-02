import { Suspense } from "react"

import type { AccessoryKind, AccessoryType } from "@/lib/api"
import type { ComboboxOption } from "@/components/ui/combobox"
import { Loading } from "@/components/loading"
import { LazyModelViewer } from "@/components/model-viewer-card"

// A rack part (a cable manager, a blanking panel, a shelf) to pick and to
// look at: its front beside its name, and its 3D model.

/** A part that goes in a rack, not in a port. */
export const isRackPart = (kind: AccessoryKind) =>
  kind === "cable-manager" || kind === "blanking" || kind === "shelf"

/** The part's front, in a row of a list. */
export function RackPartThumb({
  part,
}: {
  part: Pick<AccessoryType, "front_image">
}) {
  if (!part.front_image) return <span className="inline-block w-24 shrink-0" />
  return (
    <img
      src={part.front_image}
      alt=""
      loading="lazy"
      className="h-6 w-24 shrink-0 object-contain"
    />
  )
}

/** A part as a picker's option. */
export function rackPartOption(a: AccessoryType): ComboboxOption {
  return {
    value: a.id,
    label: a.name,
    hint: a.u_height ? `${a.u_height}U` : undefined,
    leading: a.front_image ? <RackPartThumb part={a} /> : undefined,
  }
}

/** The picked part's 3D model; it turns on a drag. */
export function RackPartPreview({ part }: { part: AccessoryType }) {
  if (!part.model_url) return null
  return (
    <div className="overflow-hidden rounded-md border border-border bg-card">
      <Suspense fallback={<Loading className="h-44" label={false} />}>
        <LazyModelViewer
          key={part.id}
          model={{ url: part.model_url, fit: "native", up: "y", front: "+z" }}
          markers={false}
          view={{ preset: "iso", n: 0 }}
          className="h-44 w-full"
        />
      </Suspense>
    </div>
  )
}
