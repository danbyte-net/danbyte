import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import type {
  ChannelKind,
  CheckStatus,
  DeviceRoleOption,
  MinSeverity,
  NotificationChannel,
} from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { patchVersioned, useOpened } from "@/lib/edit-conflict"
import { Badge } from "@/components/ui/badge"
import { Textarea } from "@/components/ui/textarea"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Field,
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormFooter,
  FormSection,
  FormSelect,
  FormTags,
  FormText,
  useFieldErrors,
} from "@/components/forms"
import type { SelectOption } from "@/components/forms"
import { IdMultiSelect, withKnown } from "@/components/cells/id-multi-select"
import { PrefixPicker } from "@/components/prefix-picker"
import { DevicePicker } from "@/components/device-picker"
import { CheckStatusBadge } from "./status-badge"
import { CHANNEL_KINDS } from "./channels-list"
import type { OnCallTeam } from "@/lib/oncall"
import { useMe } from "@/lib/use-me"
import { useSiteOptions } from "@/lib/use-site-options"

const TRIGGER_STATUSES: CheckStatus[] = ["down", "stale", "degraded"]

// The channels table tints min-severity with these variants; the picker shows
// the same pill so the two never disagree.
const SEV_VARIANT: Record<
  MinSeverity,
  "destructive" | "warning" | "secondary"
> = { critical: "destructive", warning: "warning", info: "secondary" }

const SEVERITIES: SelectOption[] = (
  [
    { value: "info", label: "Info and up (everything)" },
    { value: "warning", label: "Warning and up" },
    { value: "critical", label: "Critical only" },
  ] as { value: MinSeverity; label: string }[]
).map((s) => ({
  value: s.value,
  label: (
    <span className="flex items-center gap-2">
      <Badge variant={SEV_VARIANT[s.value]} className="capitalize">
        {s.value}
      </Badge>
      <span className="text-muted-foreground">{s.label}</span>
    </span>
  ),
}))

const idsOf = (rows: readonly { id: string }[] | undefined) =>
  (rows ?? []).map((r) => r.id)

const URL_KINDS: ChannelKind[] = ["slack", "teams", "discord", "webhook"]
/** The kinds that can tell the person on call. */
const ONCALL_KINDS: ChannelKind[] = ["email", "teams", "pagerduty"]

/** What on-call teams do on a channel of this kind. */
const TEAMS_INFO: Partial<Record<ChannelKind, string>> = {
  email: "The person on call in each team gets the mail.",
  teams:
    "The person on call in each team is mentioned in alerts, with a button to acknowledge.",
  pagerduty:
    "Problems that users report to these teams open an incident too. Alerts don't need a team here.",
}

export function ChannelForm({
  channel,
  teamId,
  onSaved,
  onCancel,
}: {
  channel?: NotificationChannel
  /** A new channel starts as an email channel for this on-call team. */
  teamId?: string
  onSaved: () => void
  onCancel: () => void
}) {
  const qc = useQueryClient()
  const isEdit = !!channel
  const opened = useOpened(channel)
  const cfg = (channel?.config ?? {}) as Record<string, unknown>

  const [name, setName] = useState(channel?.name ?? "")
  const [kind, setKind] = useState<ChannelKind>(
    channel?.kind ?? (teamId ? "email" : "slack")
  )
  const [minSeverity, setMinSeverity] = useState<MinSeverity>(
    channel?.min_severity ?? "warning"
  )
  const [enabled, setEnabled] = useState(channel?.enabled ?? true)
  const [statuses, setStatuses] = useState<CheckStatus[]>(
    channel?.on_statuses ?? []
  )
  // Write-only like the bot token: the webhook URL and the routing key are
  // credentials, never read back, so blank means "keep the stored one".
  const [url, setUrl] = useState("")
  const [routingKey, setRoutingKey] = useState("")
  const urlStored = channel?.url_set ?? false
  const keyStored = channel?.routing_key_set ?? false
  const [region, setRegion] = useState(cfg.region === "eu" ? "eu" : "us")
  const [apiKey, setApiKey] = useState("")
  const [removeApiKey, setRemoveApiKey] = useState(false)
  const apiKeyStored = channel?.api_key_set ?? false
  const [chatId, setChatId] = useState(String(cfg.chat_id ?? ""))
  const [threadId, setThreadId] = useState(String(cfg.message_thread_id ?? ""))
  // Write-only: a stored token never comes back, so blank means "keep it".
  const [botToken, setBotToken] = useState("")
  const tokenStored = channel?.bot_token_set ?? false
  const [recipients, setRecipients] = useState(
    Array.isArray(cfg.recipients) ? (cfg.recipients as string[]).join("\n") : ""
  )
  const [sendStatusChanges, setSendStatusChanges] = useState(
    channel?.send_status_changes ?? false
  )
  const [statusMode, setStatusMode] = useState<"instant" | "batched">(
    channel?.status_change_mode ?? "batched"
  )
  const [statusInterval, setStatusInterval] = useState(
    String(channel?.status_change_interval_minutes ?? 30)
  )
  const [matchPrefix, setMatchPrefix] = useState<string | null>(
    channel?.match_prefix ?? null
  )
  const [matchDevice, setMatchDevice] = useState<string | null>(
    channel?.match_device ?? null
  )
  const [scopeKind, setScopeKind] = useState<"all" | "prefix" | "device">(
    channel?.match_device ? "device" : channel?.match_prefix ? "prefix" : "all"
  )

  const { canDo } = useMe()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()
  // A channel's target is one field to the server; this one says which it is.
  const topicError =
    "config" in fieldErrors && fieldErrors.config.includes("message_thread_id")
  const apiKeyError =
    "config" in fieldErrors && fieldErrors.config.includes("API key")
  const [teamIds, setTeamIds] = useState(() =>
    channel || !teamId ? idsOf(channel?.oncall_teams) : [teamId]
  )
  const [siteIds, setSiteIds] = useState(() => idsOf(channel?.sites))
  const [roleIds, setRoleIds] = useState(() => idsOf(channel?.roles))
  const [tagIds, setTagIds] = useState(() =>
    (channel?.tags ?? []).map((t) => t.id)
  )
  const [tellTurns, setTellTurns] = useState(channel?.oncall_turns ?? false)
  const [tellProblems, setTellProblems] = useState(
    channel?.oncall_problems ?? true
  )
  const seesTeams = canDo("oncallteam", "view")
  const teams = useQuery({
    queryKey: ["oncall", "teams"],
    queryFn: () => apiAll<OnCallTeam>("/api/oncall/teams/"),
    enabled: ONCALL_KINDS.includes(kind) && seesTeams,
  })
  const sites = useSiteOptions()
  const roles = useQuery({
    queryKey: ["device-roles-picker"],
    queryFn: () => apiAll<DeviceRoleOption>("/api/device-roles/?picker=1"),
    staleTime: 10 * 60_000,
  })

  const buildConfig = (): Record<string, unknown> => {
    if (URL_KINDS.includes(kind)) return url.trim() ? { url: url.trim() } : {}
    if (kind === "pagerduty")
      return {
        region,
        ...(routingKey.trim() ? { routing_key: routingKey.trim() } : {}),
        ...(apiKey.trim()
          ? { api_key: apiKey.trim() }
          : removeApiKey
            ? { api_key: "" }
            : {}),
      }
    if (kind === "telegram")
      return {
        chat_id: chatId.trim(),
        ...(threadId.trim() ? { message_thread_id: threadId.trim() } : {}),
      }
    if (kind === "email")
      return {
        recipients: recipients
          .split(/[\n,]/)
          .map((s) => s.trim())
          .filter(Boolean),
      }
    return {}
  }

  const teamsField = seesTeams && (
    <Field
      label={kind === "pagerduty" ? "Problems reported to" : "On-call teams"}
      info={TEAMS_INFO[kind]}
      error={fieldErrors.oncall_team_ids}
    >
      <IdMultiSelect
        options={withKnown(
          (teams.data?.results ?? []).map((t) => ({
            id: t.id,
            name: t.name,
            color: t.color,
          })),
          channel?.oncall_teams
        )}
        value={teamIds}
        onChange={setTeamIds}
        placeholder="Add team…"
        searchPlaceholder="Search teams…"
        emptyText="No on-call teams."
      />
    </Field>
  )

  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        kind,
        enabled,
        min_severity: minSeverity,
        on_statuses: statuses,
        config: buildConfig(),
        // Omitted unless typed, so an edit keeps the stored token.
        ...(kind === "telegram" && botToken.trim()
          ? { bot_token: botToken.trim() }
          : {}),
        send_status_changes: sendStatusChanges,
        status_change_mode: statusMode,
        status_change_interval_minutes: Number(statusInterval) || 30,
        match_prefix: scopeKind === "prefix" ? matchPrefix : null,
        match_device: scopeKind === "device" ? matchDevice : null,
        oncall_team_ids: !ONCALL_KINDS.includes(kind)
          ? []
          : seesTeams
            ? teamIds
            : undefined,
        oncall_turns: kind === "teams" && teamIds.length > 0 && tellTurns,
        // On a PagerDuty channel the teams are there for nothing else.
        oncall_problems: kind === "pagerduty" || tellProblems,
        site_ids: siteIds,
        role_ids: roleIds,
        tag_ids: tagIds,
      }
      return isEdit
        ? patchVersioned(
            `/api/monitoring/channels/${channel!.id}/`,
            body,
            opened
          )
        : api("/api/monitoring/channels/", {
            method: "POST",
            body: JSON.stringify(body),
          })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["channels"] })
      qc.invalidateQueries({ queryKey: ["oncall"] })
      toast.success(isEdit ? `Saved ${name.trim()}` : `Created ${name.trim()}`)
      onSaved()
    },
    onError: (err) => {
      const said = handleApiError(err)
      if (said) toast.error(said)
    },
  })

  const toggle = (v: CheckStatus) =>
    setStatuses((s) => (s.includes(v) ? s.filter((x) => x !== v) : [...s, v]))

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        reset()
        if (name.trim()) save.mutate()
      }}
      className="@container grid gap-4"
    >
      <FormColumns>
        <FormColumn>
          <FormSection title="Channel" card>
            <FormText
              label="Name"
              required
              autoFocus
              value={name}
              onChange={setName}
              placeholder="Ops Slack"
              error={fieldErrors.name}
            />

            <FormSelect
              label="Transport"
              required
              value={kind}
              onChange={(v) => setKind((v as ChannelKind) ?? "slack")}
              options={CHANNEL_KINDS}
              error={fieldErrors.kind}
            />

            <FormCheckbox
              label="Enabled"
              checked={enabled}
              onChange={setEnabled}
            />
          </FormSection>

          <FormSection title="Delivery target" card>
            {URL_KINDS.includes(kind) && (
              <FormText
                label="Webhook URL"
                required={!urlStored}
                type="password"
                autoComplete="new-password"
                mono
                value={url}
                onChange={setUrl}
                placeholder={
                  urlStored ? "Stored - type to replace" : "https://hooks…"
                }
                hint={
                  kind === "slack"
                    ? "Slack incoming-webhook URL"
                    : kind === "teams"
                      ? "Teams incoming-webhook URL"
                      : kind === "discord"
                        ? "Discord webhook URL"
                        : "HTTP endpoint to POST the alert JSON to"
                }
                error={fieldErrors.config}
              />
            )}

            {kind === "teams" && (
              <>
                {teamsField}
                {teamIds.length > 0 && (
                  <Field label="Also send">
                    <div className="grid gap-2">
                      <FormCheckbox
                        label="Problems that users report to these teams"
                        checked={tellProblems}
                        onChange={setTellProblems}
                      />
                      <FormCheckbox
                        label="When somebody else comes on call"
                        checked={tellTurns}
                        onChange={setTellTurns}
                      />
                    </div>
                  </Field>
                )}
              </>
            )}

            {kind === "pagerduty" && (
              <>
                <FormSelect
                  label="Region"
                  value={region}
                  onChange={(v) => setRegion(v === "eu" ? "eu" : "us")}
                  options={[
                    { value: "us", label: "United States" },
                    { value: "eu", label: "Europe" },
                  ]}
                  info="Where your PagerDuty account is. The address of a European account ends in eu.pagerduty.com."
                />
                <FormText
                  label="Integration key"
                  required={!keyStored}
                  type="password"
                  autoComplete="new-password"
                  mono
                  value={routingKey}
                  onChange={setRoutingKey}
                  placeholder={
                    keyStored
                      ? "Stored - type to replace"
                      : "R0123456789ABCDEF…"
                  }
                  info="Sends alerts to a service in PagerDuty. You find it on the service, under Integrations, on an Events API v2 integration."
                  error={apiKeyError ? undefined : fieldErrors.config}
                />
                <FormText
                  label="API key"
                  hint="optional"
                  type="password"
                  autoComplete="new-password"
                  mono
                  value={apiKey}
                  onChange={setApiKey}
                  placeholder={apiKeyStored ? "Stored - type to replace" : ""}
                  info="With it, an incident acknowledged in PagerDuty is acknowledged here too. Make a read-only key in PagerDuty under Integrations, API Access Keys."
                  error={
                    apiKeyError
                      ? fieldErrors.config
                      : channel?.sync_error || undefined
                  }
                />
                {apiKeyStored && !apiKey.trim() && (
                  <FormCheckbox
                    label="Remove the stored API key"
                    checked={removeApiKey}
                    onChange={setRemoveApiKey}
                  />
                )}
                {teamsField}
              </>
            )}

            {kind === "telegram" && (
              <>
                <FormText
                  label="Bot token"
                  required={!tokenStored}
                  mono
                  type="password"
                  autoComplete="new-password"
                  value={botToken}
                  onChange={setBotToken}
                  placeholder={
                    tokenStored
                      ? "Stored - leave blank to keep"
                      : "123456:ABC-DEF…"
                  }
                  hint="From @BotFather. Stored encrypted and never read back."
                  error={fieldErrors.bot_token}
                />
                <FormText
                  label="Chat ID"
                  required
                  mono
                  value={chatId}
                  onChange={setChatId}
                  placeholder="-1001234567890"
                  hint="User, group, supergroup or channel. Add the bot there first."
                  error={topicError ? undefined : fieldErrors.config}
                />
                <FormText
                  label="Topic ID"
                  mono
                  value={threadId}
                  onChange={setThreadId}
                  placeholder="Optional"
                  hint="Only for a group with Topics enabled."
                  error={topicError ? fieldErrors.config : undefined}
                  inputClassName="w-40"
                />
              </>
            )}

            {kind === "email" && (
              <>
                {teamsField}
                {/* Shared Field + Textarea rather than FormTextarea: the native
                    `required` guard is part of this form's behaviour and
                    FormTextarea does not forward it. */}
                <Field
                  label="Recipients"
                  required={teamIds.length === 0}
                  hint="One address per line (or comma-separated)"
                  error={fieldErrors.config}
                >
                  <Textarea
                    value={recipients}
                    onChange={(e) => setRecipients(e.target.value)}
                    placeholder="oncall@acme.com&#10;noc@acme.com"
                    className="min-h-20 font-mono text-[13px]"
                    required={teamIds.length === 0}
                  />
                </Field>
              </>
            )}
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Alert filtering" card>
            <FormSelect
              label="Minimum severity"
              hint="Alerts below this severity are not sent to this channel."
              value={minSeverity}
              onChange={(v) => setMinSeverity((v as MinSeverity) ?? "warning")}
              options={SEVERITIES}
            />

            <Field
              label="Only these statuses"
              hint="Leave all unticked to send for any bad status."
            >
              <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                {TRIGGER_STATUSES.map((s) => (
                  <label
                    key={s}
                    className="flex items-center gap-2 text-[13px]"
                  >
                    <Checkbox
                      checked={statuses.includes(s)}
                      onCheckedChange={() => toggle(s)}
                    />
                    <CheckStatusBadge status={s} />
                  </label>
                ))}
              </div>
            </Field>
          </FormSection>

          <FormSection
            title="Only for"
            info="Counts for every message of the channel. When you fill in more than one, all of them must match."
            card
          >
            <Field label="Sites" error={fieldErrors.site_ids}>
              <IdMultiSelect
                options={withKnown(sites.options, channel?.sites)}
                value={siteIds}
                onChange={setSiteIds}
                placeholder="Add site…"
                searchPlaceholder="Search sites…"
                emptyText="No sites."
              />
            </Field>
            <Field label="Device roles" error={fieldErrors.role_ids}>
              <IdMultiSelect
                options={withKnown(
                  (roles.data?.results ?? []).map((r) => ({
                    id: r.id,
                    name: r.name,
                    color: r.color,
                  })),
                  // Set, even to null: it is a coloured row.
                  channel?.roles?.map((r) => ({ ...r, color: r.color ?? null }))
                )}
                value={roleIds}
                onChange={setRoleIds}
                placeholder="Add role…"
                searchPlaceholder="Search roles…"
                emptyText="No device roles."
              />
            </Field>
            <FormTags
              label="Tags"
              value={tagIds}
              onChange={setTagIds}
              error={fieldErrors.tag_ids}
            />
          </FormSection>

          <FormSection title="Status changes" card>
            <FormCheckbox
              label="Send raw status changes"
              hint="Email/post every status change for matching IPs, independent of alert rules."
              checked={sendStatusChanges}
              onChange={setSendStatusChanges}
            />

            {sendStatusChanges && (
              <div className="grid gap-3 pl-6">
                <FormSelect
                  label="Delivery"
                  value={statusMode}
                  onChange={(v) =>
                    setStatusMode((v as "instant" | "batched") ?? "batched")
                  }
                  options={[
                    { value: "instant", label: "Instant (per check batch)" },
                    {
                      value: "batched",
                      label: "Batched - a periodic mini-digest",
                    },
                  ]}
                />
                {statusMode === "batched" && (
                  <FormText
                    label="Digest interval"
                    type="number"
                    mono
                    min={1}
                    value={statusInterval}
                    onChange={setStatusInterval}
                    hint="Minutes between mini-digests."
                    error={fieldErrors.status_change_interval_minutes}
                    inputClassName="w-32"
                  />
                )}
                <FormSelect
                  label="Scope"
                  value={scopeKind}
                  onChange={(v) =>
                    setScopeKind((v as "all" | "prefix" | "device") ?? "all")
                  }
                  options={[
                    { value: "all", label: "Everything" },
                    { value: "prefix", label: "Only a subnet" },
                    { value: "device", label: "Only a device" },
                  ]}
                />
                {scopeKind === "prefix" && (
                  <PrefixPicker
                    label="Subnet"
                    value={matchPrefix}
                    onChange={setMatchPrefix}
                    error={fieldErrors.match_prefix}
                  />
                )}
                {scopeKind === "device" && (
                  <DevicePicker
                    label="Device"
                    value={matchDevice}
                    onChange={setMatchDevice}
                    error={fieldErrors.match_device}
                  />
                )}
                <p className="text-[12px] text-muted-foreground">
                  The status filter also applies here - leave it unticked to
                  notify on every change.
                </p>
              </div>
            )}
          </FormSection>
        </FormColumn>
      </FormColumns>

      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={isEdit ? "Save channel" : "Create channel"}
      />
    </form>
  )
}
