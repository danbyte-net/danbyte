import { useState } from "react"

import type { TenantPicture } from "@/lib/api"
import { cn } from "@/lib/utils"

const SIZES = {
  sm: "size-5 rounded-md text-[10px]",
  md: "size-6 rounded-md text-[10px]",
  lg: "size-8 rounded-lg",
} as const

/** A tenant: its picture, or its first letter on its color. The one tile
 * every surface draws. The server says on which ground the picture reads
 * (core/pictures.py), so that is the same in light and dark. */
export function TenantTile({
  tenant,
  size = "md",
}: {
  tenant: {
    name: string
    color: string
    picture?: TenantPicture | null
  } | null
  size?: keyof typeof SIZES
}) {
  const [broken, setBroken] = useState("")
  const picture = tenant?.picture
  const base = cn(
    "flex aspect-square shrink-0 items-center justify-center",
    SIZES[size]
  )
  if (picture && picture.url !== broken)
    return (
      <span
        data-tenant-tile={picture.ground}
        className={cn(
          base,
          "overflow-hidden border border-border",
          picture.ground === "dark" ? "bg-zinc-800" : "bg-white"
        )}
      >
        <img
          src={picture.url}
          alt=""
          className="size-full object-contain"
          onError={() => setBroken(picture.url)}
        />
      </span>
    )
  return (
    <span
      data-tenant-tile="letter"
      className={cn(
        base,
        size === "lg"
          ? "text-sidebar-primary-foreground"
          : tenant?.color
            ? "text-white"
            : "text-foreground"
      )}
      style={{
        backgroundColor:
          tenant?.color ||
          (size === "lg" ? "var(--sidebar-primary)" : "var(--muted)"),
      }}
    >
      {tenant?.name.slice(0, 1).toUpperCase() ?? "·"}
    </span>
  )
}
