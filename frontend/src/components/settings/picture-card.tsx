import { useRef } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Check } from "lucide-react"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type { Me, UserAvatarInfo } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { AVATAR_CLASSES, AVATAR_PALETTE } from "@/lib/avatar"
import type { AvatarColor } from "@/lib/avatar"
import { useMe } from "@/lib/use-me"
import { SettingsCard } from "@/components/settings/settings-card"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { UserAvatar } from "@/components/user-avatar"
import { cn } from "@/lib/utils"

const ENDPOINT = "/api/me/avatar/"
const ACCEPT = "image/png,image/jpeg,image/gif,image/webp"

/** Your picture (upload/remove) and your colour, for your avatar everywhere. */
export function PictureCard() {
  const { me } = useMe()
  const qc = useQueryClient()
  const file = useRef<HTMLInputElement>(null)
  const name = me.display_name || me.username || ""

  const landed = (avatar: UserAvatarInfo) => {
    qc.setQueryData<Me>(["me"], (old) => (old ? { ...old, avatar } : old))
    // Lists that name you carry the old picture until they refetch.
    qc.invalidateQueries({ queryKey: ["people"] })
  }
  const upload = useMutation({
    mutationFn: (f: File) => {
      const fd = new FormData()
      fd.append("file", f)
      return api<UserAvatarInfo>(ENDPOINT, { method: "POST", body: fd })
    },
    onSuccess: (a) => {
      landed(a)
      toast.success("Picture saved")
    },
    onError: (err) => apiErrorToast(err, "Couldn't save the picture."),
  })
  const remove = useMutation({
    mutationFn: () => api<UserAvatarInfo>(ENDPOINT, { method: "DELETE" }),
    onSuccess: (a) => {
      landed(a)
      toast.success("Picture removed")
    },
    onError: (err) => apiErrorToast(err),
  })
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
      <div className="flex items-center gap-3">
        <UserAvatar name={name} avatar={me.avatar} id={me.id} size="lg" />
        <input
          ref={file}
          type="file"
          accept={ACCEPT}
          className="hidden"
          aria-label="Picture file"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) upload.mutate(f)
            e.target.value = ""
          }}
        />
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={upload.isPending}
          onClick={() => file.current?.click()}
        >
          {upload.isPending ? "Uploading…" : "Upload"}
        </Button>
        {me.avatar?.url && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={remove.isPending}
            onClick={() => remove.mutate()}
          >
            {remove.isPending ? "Removing…" : "Remove"}
          </Button>
        )}
      </div>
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
