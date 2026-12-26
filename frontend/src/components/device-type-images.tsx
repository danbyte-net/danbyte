import { useRef, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { ImageUp, Trash2 } from "lucide-react"

import { api, ApiError, type DeviceType } from "@/lib/api"
import { Button } from "@/components/ui/button"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { useMe } from "@/lib/use-me"

// Longest-edge targets for the in-place resize. Uploads already cap at 2000,
// so the menu only shrinks further.
const RESIZE_STEPS = ["1600", "1200", "800"] as const

type Face = "front" | "rear" | "iso"

/**
 * Front/rear rack-face image management for a device type. Each face shows the
 * current image (or an empty drop target) with Upload / Replace + Remove
 * controls. Uploads hit the multipart `images` action; the rack elevation
 * paints whichever face the user is viewing.
 */
export function DeviceTypeImages({ deviceType }: { deviceType: DeviceType }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <FaceCard deviceType={deviceType} face="front" />
      <FaceCard deviceType={deviceType} face="rear" />
      {deviceType.iso_image && <FaceCard deviceType={deviceType} face="iso" />}
    </div>
  )
}

function FaceCard({
  deviceType,
  face,
}: {
  deviceType: DeviceType
  face: Face
}) {
  const qc = useQueryClient()
  const { canDo } = useMe()
  const canChange = canDo("devicetype", "change")
  const inputRef = useRef<HTMLInputElement>(null)
  const [error, setError] = useState<string | null>(null)
  const [px, setPx] = useState<{ w: number; h: number } | null>(null)
  const [confirming, setConfirming] = useState(false)
  const image =
    face === "iso"
      ? (deviceType.iso_image ?? null)
      : face === "rear"
        ? deviceType.rear_image
        : deviceType.front_image
  const label = face === "iso" ? "3D" : face === "rear" ? "Rear" : "Front"

  const invalidate = (next: DeviceType) => {
    qc.setQueryData(["device-type", deviceType.id], next)
    qc.invalidateQueries({ queryKey: ["device-type", deviceType.id] })
    // Elevations read the image off the device's nested device_type.
    qc.invalidateQueries({ queryKey: ["rack-devices"] })
    qc.invalidateQueries({ queryKey: ["cabinet-devices"] })
  }

  const upload = useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData()
      fd.append(`${face}_image`, file)
      return api<DeviceType>(`/api/device-types/${deviceType.id}/images/`, {
        method: "POST",
        body: fd,
      })
    },
    onSuccess: invalidate,
    onError: (e) =>
      setError(e instanceof ApiError ? e.message : "Upload failed"),
  })

  const resize = useMutation({
    mutationFn: (maxEdge: string) => {
      const fd = new FormData()
      fd.append(`resize_${face}`, maxEdge)
      return api<DeviceType>(`/api/device-types/${deviceType.id}/images/`, {
        method: "POST",
        body: fd,
      })
    },
    onSuccess: (next) => {
      setPx(null) // re-measured when the new file loads
      invalidate(next)
    },
    onError: (e) =>
      setError(e instanceof ApiError ? e.message : "Resize failed"),
  })

  const clear = useMutation({
    mutationFn: () => {
      const fd = new FormData()
      fd.append(`clear_${face}`, "1")
      return api<DeviceType>(`/api/device-types/${deviceType.id}/images/`, {
        method: "POST",
        body: fd,
      })
    },
    onSuccess: (next) => {
      setConfirming(false)
      invalidate(next)
    },
    onError: (e) =>
      setError(e instanceof ApiError ? e.message : "Remove failed"),
  })

  const busy = upload.isPending || clear.isPending || resize.isPending

  return (
    <div className="rounded-lg border border-border bg-card p-3">
      <div className="mb-2 flex items-center justify-between">
        <span className="text-[11px] font-semibold tracking-[0.08em] text-muted-foreground uppercase">
          {label} image
        </span>
        {image && canChange && (
          <Button
            size="sm"
            variant="ghost"
            className="h-6 px-1.5 text-destructive hover:text-destructive"
            disabled={busy}
            onClick={() => {
              setError(null)
              setConfirming(true)
            }}
          >
            <Trash2 className="h-3.5 w-3.5" /> Remove
          </Button>
        )}
      </div>

      <div
        className={`flex ${face === "iso" ? "aspect-[4/3]" : "aspect-[6/1]"} w-full items-center justify-center overflow-hidden rounded-md border border-dashed border-border bg-muted`}
      >
        {image ? (
          <img
            src={image}
            alt={`${label} of ${deviceType.name}`}
            className="h-full w-full object-contain"
            onLoad={(e) =>
              setPx({
                w: e.currentTarget.naturalWidth,
                h: e.currentTarget.naturalHeight,
              })
            }
          />
        ) : (
          <span className="text-[11px] text-muted-foreground">
            No {label.toLowerCase()} image
          </span>
        )}
      </div>

      <input
        ref={inputRef}
        type="file"
        accept="image/*"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0]
          e.target.value = "" // allow re-selecting the same file
          if (file) {
            setError(null)
            upload.mutate(file)
          }
        }}
      />
      {image && px && (
        <p className="num mt-1.5 text-[11px] text-muted-foreground">
          {px.w} × {px.h} px
        </p>
      )}
      {canChange && (
        <div className="mt-2 flex items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            className="flex-1"
            disabled={busy}
            onClick={() => inputRef.current?.click()}
          >
            <ImageUp className="h-3.5 w-3.5" />
            {busy ? "Working…" : image ? "Replace" : "Upload"}
          </Button>
          {image && (
            <Select
              value=""
              onValueChange={(v) => {
                setError(null)
                resize.mutate(v)
              }}
              disabled={busy}
            >
              <SelectTrigger
                aria-label="Resize to"
                size="sm"
                className="w-32 text-[11px]"
              >
                <SelectValue placeholder="Resize to…" />
              </SelectTrigger>
              <SelectContent>
                {RESIZE_STEPS.filter(
                  (r) => !px || Number(r) < Math.max(px.w, px.h)
                ).map((r) => (
                  <SelectItem key={r} value={r}>
                    {r} px
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </div>
      )}

      {error && <p className="mt-1.5 text-[11px] text-destructive">{error}</p>}

      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Remove the {label.toLowerCase()} image?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This permanently removes the uploaded {label.toLowerCase()} image
              of {deviceType.name}. This action can't be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={clear.isPending}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              writes="POST /api/device-types/{}/images/"
              variant="destructive"
              disabled={clear.isPending}
              onClick={(e) => {
                e.preventDefault()
                clear.mutate()
              }}
            >
              {clear.isPending ? "Removing…" : "Remove"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
