import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Check } from "lucide-react"

import { api } from "@/lib/api"
import type { Me, UserAvatarInfo } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { AVATAR_CLASSES, AVATAR_PALETTE } from "@/lib/avatar"
import type { AvatarColor } from "@/lib/avatar"
import { useMe } from "@/lib/use-me"
import { PictureUpload } from "@/components/picture-upload"
import { SettingsCard } from "@/components/settings/settings-card"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { UserAvatar } from "@/components/user-avatar"
import { cn } from "@/lib/utils"

const ENDPOINT = "/api/me/avatar/"

/** Your picture (upload/remove) and your colour, for your avatar everywhere. */
export function PictureCard() {
  const { me } = useMe()
  const qc = useQueryClient()
  const name = me.display_name || me.username || ""

  const landed = (avatar: UserAvatarInfo) => {
    qc.setQueryData<Me>(["me"], (old) => (old ? { ...old, avatar } : old))
    // Lists that name you carry the old picture until they refetch.
    qc.invalidateQueries({ queryKey: ["people"] })
  }
  const color = useMutation({
    mutationFn: (c: AvatarColor) =>
      api<UserAvatarInfo>(ENDPOINT, {
        method: "PATCH",
        body: JSON.stringify({ color: c }),
      }),
    onSuccess: landed,
    onError: (err) => apiErrorToast(err),
  })
  const current = me.avatar?.color

  return (
    <SettingsCard title="Picture">
      <PictureUpload<UserAvatarInfo>
        endpoint={ENDPOINT}
        has={!!me.avatar?.url}
        onChange={landed}
      >
        <UserAvatar name={name} avatar={me.avatar} id={me.id} size="lg" />
      </PictureUpload>
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        {AVATAR_PALETTE.map((c) => {
          const on = c === current
          return (
            <Tooltip key={c}>
              <TooltipTrigger asChild>
                <button
                  type="button"
                  aria-label={c}
                  aria-pressed={on}
                  disabled={color.isPending}
                  onClick={() => color.mutate(c)}
                  className={cn(
                    "flex size-6 items-center justify-center rounded-full ring-offset-1 ring-offset-background focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                    AVATAR_CLASSES[c],
                    on && "ring-2 ring-primary"
                  )}
                >
                  {on && <Check className="size-3" />}
                </button>
              </TooltipTrigger>
              <TooltipContent variant="panel" className="capitalize">
                {c}
              </TooltipContent>
            </Tooltip>
          )
        })}
      </div>
    </SettingsCard>
  )
}
