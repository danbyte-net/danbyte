import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowRight } from "lucide-react"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import type {
  ServiceNowChange,
  ServiceNowEntry,
  ServiceNowSide,
} from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { DevicePicker } from "@/components/device-picker"
import { DeviceTypePicker } from "@/components/device-type-picker"
import { FormCombobox } from "@/components/forms"
import { KvTable, dash } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Section } from "@/components/ui/section"
import { TimeCell } from "@/components/cells/time-ago"
import { TagList } from "@/components/cells/tag-list"
import { serviceNowTag } from "@/components/columns/servicenow-field-columns"
import {
  ServiceNowKindBadge,
  ServiceNowRecordLink,
} from "@/components/columns/servicenow-import-columns"
import { usePickerOptions } from "./use-picker-options"

type Side = "danbyte" | "servicenow"

export function refreshServiceNow(qc: ReturnType<typeof useQueryClient>) {
  for (const key of [
    "servicenow-changes",
    "servicenow-change",
    "servicenow-links",
    "servicenow-connection",
  ])
    void qc.invalidateQueries({ queryKey: [key] })
}

/** One change of the review list: what it would do, and what has to be
 * chosen first. */
export function ServiceNowChangeDialog({
  id,
  canChange,
  onClose,
}: {
  id: string
  canChange: boolean
  onClose: () => void
}) {
  const key = ["servicenow-change", id]
  const q = useQuery({
    queryKey: key,
    queryFn: () => api<ServiceNowChange>(`/api/servicenow-changes/${id}/`),
    // What is on screen is what an accept refers to.
    refetchOnWindowFocus: false,
    retry: false,
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="3xl" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {q.data ? (
              <>
                <ServiceNowRecordLink url={q.data.url}>
                  {q.data.name}
                </ServiceNowRecordLink>
                <ServiceNowKindBadge kind={q.data.kind} />
              </>
            ) : (
              "Change"
            )}
          </DialogTitle>
        </DialogHeader>
        {q.isPending ? (
          <Loading />
        ) : q.isError ? (
          <QueryError error={q.error} />
        ) : (
          <ChangeBody
            // Other values start over with nothing chosen.
            key={q.data.version}
            change={q.data}
            canChange={canChange}
            onClose={onClose}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function ChangeBody({
  change: c,
  canChange,
  onClose,
}: {
  change: ServiceNowChange
  canChange: boolean
  onClose: () => void
}) {
  const qc = useQueryClient()
  const choose = c.entries.filter((e) => e.mode === "choose")
  const apply = c.entries.filter((e) => e.mode !== "choose")
  const [sides, setSides] = useState<Record<string, Side>>(() =>
    Object.fromEntries(choose.map((e) => [e.field, "danbyte"]))
  )
  const [site, setSite] = useState(c.site?.id ?? null)
  const [role, setRole] = useState(c.role?.id ?? null)
  const [type, setType] = useState(c.values.device_type?.value ?? null)
  const isNew = c.kind === "new"
  // A hardware asset kept in stock takes a site, not a role or a type.
  const stock = c.asset?.action === "stock"

  const show = (row: ServiceNowChange) =>
    qc.setQueryData(["servicenow-change", c.id], row)

  const accept = useMutation({
    mutationFn: () =>
      api<{ detail: string }>(`/api/servicenow-changes/${c.id}/accept/`, {
        method: "POST",
        body: JSON.stringify({
          version: c.version,
          ...(choose.length ? { choices: sides } : {}),
          // A site still to be accepted is found by the server.
          ...(isNew
            ? {
                ...(site || !c.waits_for ? { site_id: site } : {}),
                ...(stock ? {} : { role_id: role, device_type_id: type }),
              }
            : {}),
        }),
      }),
    onSuccess: (r) => {
      toast.success(r.detail)
      refreshServiceNow(qc)
      onClose()
    },
    onError: (e) => {
      apiErrorToast(e)
      const now =
        e instanceof ApiError && e.status === 409
          ? (e.body as { change?: ServiceNowChange | null } | null)?.change
          : null
      if (now) show(now)
    },
  })
  const ignore = useMutation({
    mutationFn: () =>
      api(
        `/api/servicenow-changes/${c.ignored ? "restore" : "ignore"}-selected/`,
        { method: "POST", body: JSON.stringify({ ids: [c.id] }) }
      ),
    onSuccess: () => {
      refreshServiceNow(qc)
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  const pick = useMutation({
    mutationFn: (device: string) =>
      api<ServiceNowChange>(`/api/servicenow-changes/${c.id}/pick/`, {
        method: "POST",
        body: JSON.stringify({ device_id: device }),
      }),
    onSuccess: (row) => {
      show(row)
      void qc.invalidateQueries({ queryKey: ["servicenow-changes"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const busy = accept.isPending || ignore.isPending || pick.isPending

  return (
    <div className="space-y-5">
      {c.error && <p className="text-xs text-destructive">{c.error}</p>}
      {c.reason && <p className="text-xs">{c.reason}</p>}
      {c.asset && !c.reason && c.kind !== "missing" && (
        <p className="text-xs">{c.asset.summary}</p>
      )}
      {(c.kind === "link" || c.kind === "update") && c.device && (
        <p className="flex items-center gap-2 text-xs">
          <span className="text-muted-foreground">Device</span>
          <span className="font-medium">{c.device.name}</span>
          {c.matched_by && (
            <Badge variant="outline" className="text-[10px]">
              {c.matched_by}
            </Badge>
          )}
        </p>
      )}
      {choose.length > 0 && (
        <Compare
          entries={choose}
          sides={sides}
          disabled={!canChange || c.ignored}
          onChange={setSides}
        />
      )}
      {apply.length > 0 && <Applied entries={apply} />}
      {c.kind === "link" && !c.asset && c.entries.length === 0 && (
        <p className="text-xs text-muted-foreground">No differences.</p>
      )}
      {c.kind !== "link" && c.kind !== "update" && <Facts change={c} />}
      {isNew && canChange && !c.ignored && (
        <NewDevicePicks
          siteOnly={stock}
          waitsFor={c.waits_for}
          site={site}
          onSite={setSite}
          role={role}
          onRole={setRole}
          type={type}
          onType={setType}
        />
      )}
      {(isNew || c.kind === "ambiguous") && canChange && !c.ignored && (
        <PickDevice change={c} busy={busy} onPick={(d) => pick.mutate(d)} />
      )}
      {c.notes.length > 0 && (
        <ul className="space-y-0.5 text-xs text-muted-foreground">
          {c.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      <div className="flex items-center justify-end gap-2 border-t border-border pt-3">
        <Button variant="ghost" size="sm" onClick={onClose}>
          Cancel
        </Button>
        {canChange && (
          <Button
            writes="POST /api/servicenow-changes/{}-selected/"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => ignore.mutate()}
          >
            {c.ignored
              ? ignore.isPending
                ? "Restoring…"
                : "Restore"
              : ignore.isPending
                ? "Ignoring…"
                : "Ignore"}
          </Button>
        )}
        {canChange && !c.ignored && c.kind !== "ambiguous" && (
          <Button
            writes="POST /api/servicenow-changes/{}/accept/"
            size="sm"
            disabled={busy}
            onClick={() => accept.mutate()}
          >
            {accept.isPending
              ? "Accepting…"
              : c.kind === "missing"
                ? "Unlink"
                : c.asset?.action === "unstock"
                  ? "Take out of stock"
                  : "Accept"}
          </Button>
        )}
      </div>
    </div>
  )
}

/** The fields that differ, side by side: Danbyte's value is chosen until the
 * operator picks ServiceNow's. */
function Compare({
  entries,
  sides,
  disabled,
  onChange,
}: {
  entries: ServiceNowEntry[]
  sides: Record<string, Side>
  disabled: boolean
  onChange: (v: Record<string, Side>) => void
}) {
  const all = (side: Side) =>
    onChange(Object.fromEntries(entries.map((e) => [e.field, side])))
  return (
    <Section
      title="Choose"
      actions={
        !disabled && (
          <>
            <Button size="sm" variant="outline" onClick={() => all("danbyte")}>
              All from Danbyte
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => all("servicenow")}
            >
              All from ServiceNow
            </Button>
          </>
        )
      }
    >
      <div className="grid grid-cols-[auto_minmax(0,1fr)_minmax(0,1fr)] items-stretch gap-2 text-xs">
        <span />
        <span className="text-muted-foreground">Danbyte</span>
        <span className="text-muted-foreground">ServiceNow</span>
        {entries.map((e) => (
          <div
            key={e.field}
            role="radiogroup"
            aria-label={e.label}
            className="contents"
          >
            <span className="self-center pr-2 whitespace-nowrap">
              {e.label}
            </span>
            {(["danbyte", "servicenow"] as const).map((side) => {
              const on = sides[e.field] === side
              return (
                <button
                  key={side}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  disabled={disabled}
                  onClick={() => onChange({ ...sides, [e.field]: side })}
                  className={cn(
                    "rounded-md border px-2.5 py-1.5 text-left break-words whitespace-pre-wrap",
                    on
                      ? "border-primary bg-muted font-medium"
                      : "border-border text-muted-foreground hover:bg-muted/50"
                  )}
                >
                  {e[side].label}
                </button>
              )
            })}
          </div>
        ))}
      </div>
    </Section>
  )
}

/** A tag column's value as the tag's own badge; New when it is made. */
function TagValue({ side }: { side: ServiceNowSide }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <TagList tags={[serviceNowTag({ ...side, name: side.label })]} inline />
      {side.new && (
        <Badge variant="outline" className="text-[10px]">
          New
        </Badge>
      )}
    </span>
  )
}

/** What an accept writes without asking: blanks, and fields ServiceNow owns. */
function Applied({ entries }: { entries: ServiceNowEntry[] }) {
  const rows: KvRow[] = entries.map((e) => {
    const tag = e.field.startsWith("tag:")
    return {
      label: e.label,
      value: (
        <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
          {e.danbyte.value && (
            <>
              {tag ? (
                <span className="line-through opacity-60">
                  <TagValue side={e.danbyte} />
                </span>
              ) : (
                <span className="text-muted-foreground line-through">
                  {e.danbyte.label}
                </span>
              )}
              <ArrowRight className="size-3 shrink-0 text-muted-foreground" />
            </>
          )}
          {tag ? (
            <TagValue side={e.servicenow} />
          ) : (
            <span className="break-words whitespace-pre-wrap">
              {e.servicenow.label}
            </span>
          )}
        </span>
      ),
    }
  })
  return (
    <Section title="Set from ServiceNow">
      <KvTable rows={rows} />
    </Section>
  )
}

const VALUE_LABELS: [string, string][] = [
  ["serial_number", "Serial number"],
  ["asset_tag", "Asset tag"],
  ["primary_ip", "Primary IP"],
  ["description", "Description"],
]

function Facts({ change: c }: { change: ServiceNowChange }) {
  const rows: KvRow[] = []
  const add = (label: string, value: React.ReactNode) =>
    value && rows.push({ label, value })
  add("Location", c.info.location)
  add("Manufacturer", c.info.manufacturer)
  add("Model", c.info.model)
  for (const [field, label] of VALUE_LABELS) add(label, c.values[field]?.label)
  for (const [field, v] of Object.entries(c.values))
    if (field.startsWith("cf:") && v) add(v.field ?? field.slice(3), v.label)
  for (const [field, v] of Object.entries(c.values))
    if (field.startsWith("tag:") && v)
      add(v.field ?? field.slice(4), <TagValue side={v} />)
  add("Class", c.info.class)
  add("Status", c.info.status)
  if (c.kind === "missing") {
    add("Device", c.device?.name)
    add(
      "Missing since",
      c.missing_since ? <TimeCell iso={c.missing_since} /> : dash
    )
  }
  return rows.length ? <KvTable rows={rows} /> : null
}

function NewDevicePicks({
  siteOnly,
  waitsFor,
  site,
  onSite,
  role,
  onRole,
  type,
  onType,
}: {
  siteOnly: boolean
  waitsFor: string
  site: string | null
  onSite: (v: string | null) => void
  role: string | null
  onRole: (v: string | null) => void
  type: string | null
  onType: (v: string | null) => void
}) {
  const sites = usePickerOptions("sites-picker", "/api/sites/?picker=1")
  const roles = usePickerOptions(
    "device-roles-picker",
    "/api/device-roles/?picker=1",
    true
  )
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <FormCombobox
        label="Site"
        value={site}
        onChange={onSite}
        options={sites}
        noneLabel={waitsFor ? `New: ${waitsFor}` : "No site"}
        placeholder={waitsFor ? `New: ${waitsFor}` : "No site"}
      />
      {!siteOnly && (
        <>
          <FormCombobox
            label="Role"
            value={role}
            onChange={onRole}
            options={roles}
            noneLabel="No role"
            placeholder="No role"
          />
          <DeviceTypePicker
            value={type}
            onChange={onType}
            noneLabel="No type"
            placeholder="No type"
          />
        </>
      )}
    </div>
  )
}

function PickDevice({
  change: c,
  busy,
  onPick,
}: {
  change: ServiceNowChange
  busy: boolean
  onPick: (id: string) => void
}) {
  const [device, setDevice] = useState<string | null>(null)
  return (
    <div className="space-y-2">
      {c.candidates.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {c.candidates.map((d) => (
            <Button
              writes="POST /api/servicenow-changes/{}/pick/"
              key={d.id}
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => onPick(d.id)}
            >
              Link to {d.name}
            </Button>
          ))}
        </div>
      )}
      <div className="flex items-end gap-2">
        <div className="min-w-0 flex-1">
          <DevicePicker
            label="Existing device"
            value={device}
            onChange={setDevice}
            noneLabel="None"
          />
        </div>
        <Button
          writes="POST /api/servicenow-changes/{}/pick/"
          variant="outline"
          disabled={!device || busy}
          onClick={() => device && onPick(device)}
        >
          Link
        </Button>
      </div>
    </div>
  )
}
