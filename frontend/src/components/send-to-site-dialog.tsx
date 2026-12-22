import { useState } from "react"
import { useMutation, useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import { toast } from "sonner"

import { api, ApiError } from "@/lib/api"
import type { DeliverySendResult, UserAvatarInfo } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { useEquipmentChanged, useStatusOptions } from "@/lib/site-equipment"
import { Users, X } from "lucide-react"
import {
  Field,
  FormDate,
  FormFooter,
  FormSelect,
  FormStatusSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { Loading } from "@/components/loading"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { SimpleTable } from "@/components/ui/simple-table"
import { Badge } from "@/components/ui/badge"
import { MultiCombobox } from "@/components/ui/multi-combobox"
import { UserAvatar } from "@/components/user-avatar"
import { useOnTheWayMap } from "@/components/delivery-bits"

/** A device or stock part to send. */
export interface SendRow {
  id: string
  kind: "device" | "part"
  name: string
}

interface Destinations {
  results: { id: string; name: string }[]
}

/** The sites the reader may send to. */
export function useDeliveryDestinations(enabled = true) {
  return useQuery({
    queryKey: ["delivery-destinations"],
    queryFn: () => api<Destinations>("/api/deliveries/destinations/"),
    staleTime: 60_000,
    enabled,
  })
}

/** Send equipment to another site of the tenant
 * (docs/features/deliveries.md#sending). The common case is pick a site,
 * press Send; the preview says what is in the way before anything moves. */
export function SendToSiteDialog({
  rows,
  fromSiteId,
  onClose,
  onDone,
}: {
  rows: SendRow[]
  /** The site the rows are at, left out of the destinations. */
  fromSiteId?: string | null
  onClose: () => void
  onDone?: (deliveryId: string) => void
}) {
  const nav = useNavigate()
  const changed = useEquipmentChanged()
  const { today } = useDateFormat()
  const [to, setTo] = useState<string | null>(null)
  // undefined: the default (the only planned status, else keep its own).
  const [statusPick, setStatusPick] = useState<string | null | undefined>(
    undefined
  )
  const [expected, setExpected] = useState("")
  const [more, setMore] = useState(false)
  const [carrier, setCarrier] = useState("")
  const [tracking, setTracking] = useState("")
  const [note, setNote] = useState("")
  const { fieldErrors, handleApiError, reset } = useFieldErrors()

  const devices = rows.filter((r) => r.kind === "device")
  const parts = rows.filter((r) => r.kind === "part")
  const sites = useDeliveryDestinations()
  const siteOptions = (sites.data?.results ?? [])
    .filter((s) => s.id !== fromSiteId)
    .map((s) => ({ value: s.id, label: s.name }))
  // Planned statuses offered to every kind sent. None picked keeps each
  // row's own status: the delivery itself says it is on its way.
  const deviceStatuses = useStatusOptions("device").filter((s) => s.is_planned)
  const partStatuses = useStatusOptions("inventoryitem").filter(
    (s) => s.is_planned
  )
  const statuses = (devices.length ? deviceStatuses : partStatuses).filter(
    (s) => !parts.length || partStatuses.some((p) => p.id === s.id)
  )

  const status =
    statusPick !== undefined
      ? statusPick
      : statuses.length === 1
        ? statuses[0].id
        : onlyPausing(statuses)

  // Devices already on their way: said at once, before a site is picked.
  const onTheWay = useOnTheWayMap()
  const busy = devices.filter((r) => r.id in onTheWay)

  // Whom else to tell: people and groups who see deliveries at the site.
  const [tell, setTell] = useState<TellPick[]>([])

  const body = (extra: Record<string, unknown>) => ({
    destination_id: to,
    devices: devices.map((r) => r.id),
    parts: parts.map((r) => r.id),
    status_id: status,
    keep_status: status === null,
    expected_on: expected || null,
    carrier,
    tracking,
    note,
    tell_user_ids: tell.filter((t) => t.kind === "u").map((t) => t.id),
    tell_group_ids: tell.filter((t) => t.kind === "g").map((t) => t.id),
    ...extra,
  })

  // What would happen: asked again whenever the site or status changes.
  const preview = useQuery({
    queryKey: [
      "delivery-preview",
      to,
      status,
      tell.map((t) => t.value),
      rows.map((r) => r.id),
    ],
    queryFn: () =>
      api<DeliverySendResult>("/api/deliveries/send/", {
        method: "POST",
        body: JSON.stringify(body({ dry_run: true })),
      }),
    enabled: !!to,
    retry: false,
  })

  const send = useMutation({
    mutationFn: () =>
      api<DeliverySendResult>("/api/deliveries/send/", {
        method: "POST",
        body: JSON.stringify(body({})),
      }),
    onSuccess: (r) => {
      changed()
      toast.success(`Sent to ${r.to}`)
      const id = r.delivery?.id
      if (id) {
        if (onDone) onDone(id)
        else void nav({ to: "/deliveries/$id", params: { id } })
      }
      onClose()
    },
    onError: (e) => {
      const msg = handleApiError(e)
      if (msg) toast.error(msg)
    },
  })

  const result = preview.data
  const previewError =
    preview.error instanceof ApiError ? preview.error : undefined
  const shown = (result?.rows ?? []).filter(
    (r) => r.blocked.length || r.notes.length
  )
  const nobody = result && !result.told.people && !result.told.mailbox
  const blocked = result?.blocked ?? 0
  const what = [
    devices.length &&
      `${devices.length} device${devices.length === 1 ? "" : "s"}`,
    parts.length && `${parts.length} part${parts.length === 1 ? "" : "s"}`,
  ]
    .filter(Boolean)
    .join(" and ")

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="2xl">
        <DialogHeader>
          <DialogTitle>Send to site</DialogTitle>
          <DialogDescription>
            {rows.length === 1 ? rows[0].name : what}
          </DialogDescription>
        </DialogHeader>
        {busy.length > 0 && (
          <div className="grid gap-1 rounded-md border border-destructive/50 px-3 py-2 text-xs">
            {busy.map((r) => (
              <span key={r.id}>
                {r.name} is on its way already:{" "}
                <Link
                  to="/deliveries/$id"
                  params={{ id: onTheWay[r.id].id }}
                  className="link"
                >
                  delivery {onTheWay[r.id].numid}
                </Link>
              </span>
            ))}
          </div>
        )}
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault()
            reset()
            send.mutate()
          }}
        >
          <div className="grid grid-cols-2 gap-3">
            <FormSelect
              label="To"
              value={to}
              onChange={(v) => {
                setTo(v)
                setTell([])
              }}
              options={siteOptions}
              placeholder="Pick a site"
              error={fieldErrors.destination_id}
            />
            <FormDate
              label="Expected on"
              value={expected}
              onChange={setExpected}
              min={today}
              error={fieldErrors.expected_on}
            />
          </div>
          {statuses.length > 0 && (
            <FormStatusSelect
              label="Status on the way"
              value={status}
              onChange={setStatusPick}
              options={statuses}
              noneLabel="Keep its status"
              error={fieldErrors.status_id}
            />
          )}
          {to && (
            <TellField
              siteId={to}
              value={tell}
              onChange={setTell}
              error={fieldErrors.tell_user_ids || fieldErrors.tell_group_ids}
            />
          )}
          {more ? (
            <div className="grid gap-3">
              <div className="grid grid-cols-2 gap-3">
                <FormText
                  label="Carrier"
                  value={carrier}
                  onChange={setCarrier}
                  error={fieldErrors.carrier}
                />
                <FormText
                  label="Tracking"
                  value={tracking}
                  onChange={setTracking}
                  placeholder="Number or link"
                  error={fieldErrors.tracking}
                />
              </div>
              <FormTextarea
                label="Message"
                value={note}
                onChange={setNote}
                error={fieldErrors.note}
              />
            </div>
          ) : (
            <Button
              type="button"
              variant="link"
              size="sm"
              className="h-auto justify-self-start p-0"
              onClick={() => setMore(true)}
            >
              Carrier, tracking, message
            </Button>
          )}

          {to && preview.isLoading && <Loading />}
          {previewError && (
            <p className="text-xs text-destructive">
              {fieldMessage(previewError)}
            </p>
          )}
          {result && shown.length > 0 && (
            <div className="max-h-[40vh] overflow-y-auto">
              <SimpleTable
                data={shown}
                getRowKey={(r) => r.id}
                columns={[
                  {
                    id: "name",
                    header: "Name",
                    cell: (r) => (
                      <span className="font-medium">{r.name ?? "Hidden"}</span>
                    ),
                  },
                  {
                    id: "what",
                    header: "On sending",
                    flex: true,
                    cell: (r) => (
                      <div className="grid gap-0.5 text-xs">
                        {r.blocked.map((b) => (
                          <span key={b} className="text-destructive">
                            {b}
                          </span>
                        ))}
                        {r.notes.map((n) => (
                          <span key={n} className="text-muted-foreground">
                            {n}
                          </span>
                        ))}
                      </div>
                    ),
                  },
                ]}
              />
            </div>
          )}
          <FormFooter
            writes="POST /api/deliveries/send/"
            onCancel={onClose}
            secondary={
              result && (
                <div className="grid gap-1 text-xs">
                  {nobody && (
                    <span className="text-destructive">
                      Nobody at {result.to} is told.
                    </span>
                  )}
                  {!nobody && (
                    <span className="text-muted-foreground">
                      Tells {result.told.people}{" "}
                      {result.told.people === 1 ? "person" : "people"}
                      {result.told.mailbox && " and the site's mailbox"}
                    </span>
                  )}
                  {result.checks_keep_running && (
                    <span className="text-muted-foreground">
                      Checks keep running on the way
                    </span>
                  )}
                </div>
              )
            }
            submitting={send.isPending}
            submitLabel={
              blocked
                ? `${blocked} in the way`
                : `Send ${rows.length === 1 ? "" : rows.length}`.trim()
            }
            submittingLabel="Sending…"
            disabled={!to || !result || blocked > 0 || busy.length > 0}
          />
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The first message of a refused preview. */
function fieldMessage(err: ApiError): string {
  const body = err.body as Record<string, unknown> | null
  if (body && typeof body === "object") {
    for (const v of Object.values(body)) {
      if (typeof v === "string") return v
      if (Array.isArray(v) && typeof v[0] === "string") return v[0]
    }
  }
  return err.message
}

/** The default among several planned statuses: the only one that pauses
 * checks (the built-in On the way), else none, which keeps each row's own. */
function onlyPausing(statuses: { id: string; pauses_checks?: boolean }[]) {
  const pausing = statuses.filter((s) => s.pauses_checks)
  return pausing.length === 1 ? pausing[0].id : null
}

interface TellPick {
  kind: "u" | "g"
  id: number
  value: string
  label: string
  avatar?: UserAvatarInfo
}

interface Recipients {
  people: { id: number; name: string; avatar?: UserAvatarInfo }[]
  groups: { id: number; name: string }[]
}

const TELL_TABS = [
  { value: "u", label: "People" },
  { value: "g", label: "Groups" },
]

/** The person's avatar or a group's icon, in the same slot so rows line up. */
function TellIcon({ pick }: { pick: TellPick }) {
  return pick.kind === "u" ? (
    <UserAvatar name={pick.label} avatar={pick.avatar} id={pick.id} size="sm" />
  ) : (
    <span className="flex size-5 items-center justify-center text-muted-foreground">
      <Users className="size-3.5" />
    </span>
  )
}

/** People and groups at the destination to tell besides its local IT. */
function TellField({
  siteId,
  value,
  onChange,
  error,
}: {
  siteId: string
  value: TellPick[]
  onChange: (v: TellPick[]) => void
  error?: string
}) {
  const q = useQuery({
    queryKey: ["delivery-recipients", siteId],
    queryFn: () =>
      api<Recipients>(
        `/api/deliveries/recipients/?site=${encodeURIComponent(siteId)}`
      ),
    retry: false,
  })
  const picks: TellPick[] = [
    ...(q.data?.people ?? []).map((p) => ({
      kind: "u" as const,
      id: p.id,
      value: `u:${p.id}`,
      label: p.name,
      avatar: p.avatar,
    })),
    ...(q.data?.groups ?? []).map((g) => ({
      kind: "g" as const,
      id: g.id,
      value: `g:${g.id}`,
      label: g.name,
    })),
  ]
  const taken = new Set(value.map((v) => v.value))
  return (
    <Field label="Also tell" error={error}>
      <div className="grid gap-2">
        <MultiCombobox
          options={picks
            .filter((p) => !taken.has(p.value))
            .map((p) => ({
              value: p.value,
              label: p.label,
              tab: p.kind,
              icon: <TellIcon pick={p} />,
            }))}
          tabs={TELL_TABS}
          onAdd={(picked) => {
            const byValue = new Map(picks.map((p) => [p.value, p]))
            onChange([
              ...value,
              ...picked.flatMap((p) => byValue.get(p.value) ?? []),
            ])
          }}
          placeholder="People or groups"
          searchPlaceholder="Search…"
          emptyText="Nobody else sees deliveries there."
          loading={q.isLoading}
        />
        {value.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {value.map((v) => (
              <Badge key={v.value} variant="secondary" className="gap-1 pl-1">
                {v.kind === "u" ? (
                  <UserAvatar
                    name={v.label}
                    avatar={v.avatar}
                    id={v.id}
                    size="xs"
                  />
                ) : (
                  <Users className="size-3 text-muted-foreground" />
                )}
                {v.label}
                <button
                  type="button"
                  aria-label={`Don't tell ${v.label}`}
                  onClick={() =>
                    onChange(value.filter((x) => x.value !== v.value))
                  }
                >
                  <X className="h-3 w-3" />
                </button>
              </Badge>
            ))}
          </div>
        )}
      </div>
    </Field>
  )
}
