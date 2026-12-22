import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowRight } from "lucide-react"
import { toast } from "sonner"

import { ApiError, api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type { CatalystChange, CatalystEntry } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { cn } from "@/lib/utils"
import { TimeCell } from "@/components/cells/time-ago"
import { CatalystKindBadge } from "@/components/columns/catalyst-columns"
import { DevicePicker } from "@/components/device-picker"
import { DeviceTypePicker } from "@/components/device-type-picker"
import { FormCombobox, FormStatusSelect } from "@/components/forms"
import { KvTable, dash, mono } from "@/components/kv-card"
import type { KvRow } from "@/components/kv-card"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { usePickerOptions } from "@/components/servicenow/use-picker-options"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Section } from "@/components/ui/section"
import { BayPicks, startBays } from "./module-choices"
import { refreshCatalyst } from "./refresh"

type Side = "danbyte" | "catalyst"

/** One change of the review list: what it would do, and what has to be
 * chosen first. */
export function CatalystChangeDialog({
  id,
  canChange,
  onClose,
}: {
  id: string
  canChange: boolean
  onClose: () => void
}) {
  const q = useQuery({
    queryKey: ["catalyst-change", id],
    queryFn: () => api<CatalystChange>(`/api/catalyst-changes/${id}/`),
    // What is on screen is what an accept refers to.
    refetchOnWindowFocus: false,
    retry: false,
  })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="3xl" aria-describedby={undefined}>
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {q.data?.name ?? "Change"}
            {q.data && <CatalystKindBadge kind={q.data.kind} />}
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
  change: CatalystChange
  canChange: boolean
  onClose: () => void
}) {
  const qc = useQueryClient()
  const choose = c.entries.filter((e) => e.mode === "choose")
  // The interfaces and modules have lists of their own below.
  const apply = c.entries.filter(
    (e) =>
      e.mode !== "choose" && e.field !== "interfaces" && e.field !== "modules"
  )
  const [sides, setSides] = useState<Record<string, Side>>(() =>
    Object.fromEntries(choose.map((e) => [e.field, "danbyte"]))
  )
  const [site, setSite] = useState(c.site?.id ?? null)
  const [role, setRole] = useState(c.values.role?.value ?? null)
  const [type, setType] = useState(c.values.device_type?.value ?? null)
  const [status, setStatus] = useState(c.proposed_status?.id ?? null)
  const isNew = c.kind === "new"
  const [modules, setModules] = useState(() => startBays(c.modules ?? []))
  // They are the bays of the type found: another type has its own.
  const bays =
    isNew && type !== (c.values.device_type?.value ?? null)
      ? []
      : (c.modules ?? [])
  const open = canChange && !c.ignored

  const show = (row: CatalystChange) =>
    qc.setQueryData(["catalyst-change", c.id], row)

  const accept = useMutation({
    mutationFn: () =>
      api<{ detail: string }>(`/api/catalyst-changes/${c.id}/accept/`, {
        method: "POST",
        body: JSON.stringify({
          version: c.version,
          ...(choose.length ? { choices: sides } : {}),
          ...(isNew
            ? {
                // A site still to be accepted is found by the server.
                ...(site || !c.waits_for ? { site_id: site } : {}),
                role_id: role,
                device_type_id: type,
              }
            : {}),
          ...(bays.length > 0 ? { modules } : {}),
          ...(c.kind === "missing" ? { status_id: status } : {}),
        }),
      }),
    onSuccess: (r) => {
      toast.success(r.detail)
      refreshCatalyst(qc)
      onClose()
    },
    onError: (e) => {
      apiErrorToast(e)
      const now =
        e instanceof ApiError && e.status === 409
          ? (e.body as { change?: CatalystChange | null } | null)?.change
          : null
      if (now) show(now)
    },
  })
  const ignore = useMutation({
    mutationFn: () =>
      api(
        `/api/catalyst-changes/${c.ignored ? "restore" : "ignore"}-selected/`,
        { method: "POST", body: JSON.stringify({ ids: [c.id] }) }
      ),
    onSuccess: () => {
      refreshCatalyst(qc)
      onClose()
    },
    onError: (e) => apiErrorToast(e),
  })
  const pick = useMutation({
    // Null: none of the devices, it is a new one.
    mutationFn: (device: string | null) =>
      api<CatalystChange>(`/api/catalyst-changes/${c.id}/pick/`, {
        method: "POST",
        body: JSON.stringify({ device_id: device }),
      }),
    onSuccess: (row) => {
      show(row)
      void qc.invalidateQueries({ queryKey: ["catalyst-changes"] })
    },
    onError: (e) => apiErrorToast(e),
  })
  const busy = accept.isPending || ignore.isPending || pick.isPending

  return (
    <div className="space-y-5">
      {c.error && <p className="text-xs text-destructive">{c.error}</p>}
      {c.reason && <p className="text-sm">{c.reason}</p>}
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
          disabled={!open}
          onChange={setSides}
        />
      )}
      {apply.length > 0 && <Applied entries={apply} />}
      {c.kind === "link" && c.entries.length === 0 && (
        <p className="text-xs text-muted-foreground">No differences.</p>
      )}
      {c.kind !== "link" && c.kind !== "update" && <Facts change={c} />}
      {c.interfaces && (c.interfaces.add_count || c.interfaces.set_count) ? (
        <Ports ports={c.interfaces} />
      ) : null}
      {bays.length > 0 && (
        <BayPicks
          bays={bays}
          value={modules}
          disabled={!open}
          onChange={setModules}
        />
      )}
      {isNew && open && (
        <NewDevicePicks
          waitsFor={c.waits_for}
          site={site}
          onSite={setSite}
          role={role}
          onRole={setRole}
          type={type}
          onType={setType}
        />
      )}
      {c.kind === "missing" && open && (
        <MissingStatus value={status} onChange={setStatus} />
      )}
      {(isNew || c.kind === "ambiguous") && open && (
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
            writes="POST /api/catalyst-changes/{}-selected/"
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
        {open && c.kind !== "ambiguous" && (
          <Button
            writes="POST /api/catalyst-changes/{}/accept/"
            size="sm"
            disabled={busy}
            onClick={() => accept.mutate()}
          >
            {accept.isPending
              ? "Accepting…"
              : c.kind === "missing"
                ? "Unlink"
                : "Accept"}
          </Button>
        )}
      </div>
    </div>
  )
}

/** The fields that differ, side by side: Danbyte's value is chosen until the
 * operator picks the controller's. */
function Compare({
  entries,
  sides,
  disabled,
  onChange,
}: {
  entries: CatalystEntry[]
  sides: Record<string, Side>
  disabled: boolean
  onChange: (v: Record<string, Side>) => void
}) {
  return (
    <Section title="Choose">
      <div className="grid grid-cols-[auto_minmax(0,1fr)_minmax(0,1fr)] items-stretch gap-2 text-xs">
        <span />
        <span className="text-muted-foreground">Danbyte</span>
        <span className="text-muted-foreground">Catalyst Center</span>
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
            {(["danbyte", "catalyst"] as const).map((side) => {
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
                    "rounded-md border px-2.5 py-1.5 text-left break-words",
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

/** What an accept writes without asking: blanks, and fields the controller
 * owns. */
function Applied({ entries }: { entries: CatalystEntry[] }) {
  const rows: KvRow[] = entries.map((e) => ({
    label: e.label,
    value: (
      <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
        {e.danbyte.value && (
          <>
            <span className="text-muted-foreground line-through">
              {e.danbyte.label}
            </span>
            <ArrowRight className="size-3 shrink-0 text-muted-foreground" />
          </>
        )}
        <span className="break-words">{e.catalyst.label}</span>
      </span>
    ),
  }))
  return (
    <Section title="Set from Catalyst Center">
      <KvTable rows={rows} />
    </Section>
  )
}

function Facts({ change: c }: { change: CatalystChange }) {
  const rows: KvRow[] = []
  const add = (label: string, value: React.ReactNode) =>
    value && rows.push({ label, value })
  add("Location", c.info.location)
  add("Model", c.info.model)
  add(
    "Serial number",
    c.values.serial_number && mono(c.values.serial_number.label)
  )
  add(
    "Software version",
    c.values.software_version &&
      [c.info.software, c.values.software_version.label]
        .filter(Boolean)
        .join(" ")
  )
  add(
    "Management address",
    c.values.primary_ip && mono(c.values.primary_ip.label)
  )
  add(
    "Stack",
    c.stack &&
      `${c.stack.name}, member ${c.stack.member} of ${c.stack.size}${c.stack.master ? ", active" : ""}`
  )
  add("Kind", [c.info.kind, c.info.family].filter(Boolean).join(" · "))
  add("Status there", c.info.status)
  if (c.kind === "missing") {
    add("Device", c.device?.name)
    add(
      "Not seen since",
      c.missing_since ? <TimeCell iso={c.missing_since} /> : dash
    )
  }
  return rows.length ? <KvTable rows={rows} /> : null
}

const PORT_FIELDS: Record<string, string> = {
  description: "description",
  mac_address: "MAC address",
  mtu: "MTU",
  enabled: "enabled",
}

/** The interfaces an accept adds or changes. */
function Ports({
  ports,
}: {
  ports: NonNullable<CatalystChange["interfaces"]>
}) {
  const [open, setOpen] = useState(false)
  const words = [
    ports.add_count && `${ports.add_count} new`,
    ports.set_count && `${ports.set_count} changed`,
  ].filter(Boolean)
  return (
    <Section
      title="Interfaces"
      actions={
        <>
          <span className="text-xs text-muted-foreground">
            {words.join(", ")}
          </span>
          <Button
            variant="ghost"
            size="sm"
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
          >
            {open ? "Hide" : "Show"}
          </Button>
        </>
      }
    >
      {open && (
        <ul className="grid max-h-56 grid-cols-2 gap-x-6 gap-y-1 overflow-y-auto text-xs">
          {ports.add.map((p) => (
            <li key={p.name} className="flex min-w-0 gap-2">
              <span className="font-mono text-[11px]">{p.name}</span>
              <span className="truncate text-muted-foreground">
                {p.description}
              </span>
            </li>
          ))}
          {ports.set.map((p) => (
            <li key={p.name} className="flex min-w-0 gap-2">
              <span className="font-mono text-[11px]">{p.name}</span>
              <span className="truncate text-muted-foreground">
                {Object.entries(p.fields)
                  .map(([f, v]) =>
                    f === "enabled"
                      ? v
                        ? "enabled"
                        : "disabled"
                      : `${PORT_FIELDS[f] ?? f} ${v}`
                  )
                  .join(", ")}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

function NewDevicePicks({
  waitsFor,
  site,
  onSite,
  role,
  onRole,
  type,
  onType,
}: {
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
    </div>
  )
}

/** The status a missing device gets when it is unlinked. */
function MissingStatus({
  value,
  onChange,
}: {
  value: string | null
  onChange: (v: string | null) => void
}) {
  const q = useQuery({
    queryKey: ["statuses", "device"],
    queryFn: () =>
      apiAll<{ id: string; name: string; color: string }>(
        "/api/statuses/?available_to=device"
      ),
  })
  return (
    <div className="max-w-64">
      <FormStatusSelect
        label="Set status to"
        value={value}
        onChange={onChange}
        options={q.data?.results ?? []}
        noneLabel="Leave as it is"
        placeholder="Leave as it is"
      />
    </div>
  )
}

function PickDevice({
  change: c,
  busy,
  onPick,
}: {
  change: CatalystChange
  busy: boolean
  onPick: (id: string | null) => void
}) {
  const [device, setDevice] = useState<string | null>(null)
  return (
    <div className="space-y-2">
      {(c.candidates.length > 0 || c.kind === "ambiguous") && (
        <div className="flex flex-wrap gap-2">
          {c.candidates.map((d) => (
            <Button
              writes="POST /api/catalyst-changes/{}/pick/"
              key={d.id}
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => onPick(d.id)}
            >
              Link to {d.name}
            </Button>
          ))}
          {c.kind === "ambiguous" && (
            <Button
              writes="POST /api/catalyst-changes/{}/pick/"
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() => onPick(null)}
            >
              Add as new device
            </Button>
          )}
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
          writes="POST /api/catalyst-changes/{}/pick/"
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
