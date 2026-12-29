import { X } from "lucide-react"

import { Button } from "@/components/ui/button"

import type { MountOffer } from "./use-mount-offer"

/** "Mount on tray A1"; a tray already called one is not called it twice. */
export const mountOnLabel = (tray: string, n = 1) =>
  `Mount ${n > 1 ? `${n} ` : ""}on ${/\btray\b/i.test(tray) ? "" : "tray "}${tray}`

/** After a drop on a cable tray: mount what was dropped there. */
export function MountOfferCard({
  offer,
  onMount,
  onDismiss,
}: {
  offer: MountOffer
  onMount: () => void
  onDismiss: () => void
}) {
  const n = offer.tileIds.length
  return (
    <div
      role="status"
      data-part="mount-offer"
      className="pointer-events-auto absolute top-3 left-1/2 z-20 flex -translate-x-1/2 items-center gap-1 rounded-lg border border-border bg-popover p-1 text-sm shadow-md"
    >
      <Button size="sm" className="h-7" onClick={onMount}>
        {mountOnLabel(offer.tray.name, n)}
      </Button>
      <Button
        variant="ghost"
        size="icon-xs"
        aria-label="Dismiss"
        onClick={onDismiss}
      >
        <X />
      </Button>
    </div>
  )
}
