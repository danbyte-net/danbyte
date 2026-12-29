import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"

import { api } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import type {
  HolidayCalendar,
  Paginated,
  SlaAgreement,
  SlaBurnRule,
  SlaCreditTier,
  SlaObjective,
  SlaPeriod,
  SlaTemplate,
} from "@/lib/api"
import {
  CheckList,
  Field,
  FormCheckbox,
  FormColumn,
  FormColumns,
  FormCombobox,
  FormDate,
  FormFooter,
  FormSection,
  FormSelect,
  FormText,
  FormTextarea,
  useFieldErrors,
} from "@/components/forms"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { FromTo } from "@/components/ui/from-to"
import { useOpened } from "@/lib/edit-conflict"
import { useSaveObject } from "@/lib/save-object"
import { useDateFormat } from "@/lib/datetime"
import { useMe } from "@/lib/use-me"
import { PERIOD_LABEL } from "./sla-figure"
import { BurnRulesEditor, DEFAULT_BURN_RULES } from "./sla-burn-rules"
import { CreditTiersEditor } from "./sla-credit-tiers"
import { ObjectivesEditor } from "./sla-objectives"
import { useSlaTemplates } from "./sla-templates"

const DAYS = [
  ["mon", "Monday"],
  ["tue", "Tuesday"],
  ["wed", "Wednesday"],
  ["thu", "Thursday"],
  ["fri", "Friday"],
  ["sat", "Saturday"],
  ["sun", "Sunday"],
] as const

type Hours = Record<string, { on: boolean; from: string; to: string }>

/** What the form edits: an agreement, or a template's subset of it. */
type Source = Partial<SlaAgreement>

function hoursFrom(a?: Source): Hours {
  const src = a?.service_hours ?? {}
  return Object.fromEntries(
    DAYS.map(([d], i) => {
      const span = (d in src ? src[d] : []).at(0)
      return [
        d,
        span
          ? { on: true, from: span[0], to: span[1] }
          : {
              on: i < 5 && !Object.keys(src).length,
              from: "08:00",
              to: "17:00",
            },
      ]
    })
  )
}

/** An agreement's form, or - with `asTemplate` - a template's: the rules
 * only, without who it is for, alerts and reports. */
export function SlaAgreementForm({
  agreement,
  template,
  asTemplate = false,
  onSaved,
  onCancel,
}: {
  agreement?: SlaAgreement
  /** The template being edited, with `asTemplate`. */
  template?: SlaTemplate
  asTemplate?: boolean
  onSaved: (a: { id: string }) => void
  onCancel: () => void
}) {
  const a: Source | undefined = asTemplate ? template : agreement
  const editing = asTemplate ? template : agreement
  const qc = useQueryClient()
  const opened = useOpened(editing)
  const saveObject = useSaveObject()
  const { fieldErrors, handleApiError, reset } = useFieldErrors()

  const { formatDate } = useDateFormat()
  const [name, setName] = useState(a?.name ?? "")
  const [description, setDescription] = useState(a?.description ?? "")
  const [providedFor, setProvidedFor] = useState(a?.provided_for ?? "tenant")
  const [sites, setSites] = useState<string[]>(a?.sites ?? [])
  const [customer, setCustomer] = useState<string | null>(a?.customer ?? null)
  const [customerName, setCustomerName] = useState(a?.customer_name ?? "")
  const [target, setTarget] = useState(a?.target_pct ?? "99.9")
  const [warning, setWarning] = useState(a?.warning_pct ?? "")
  const [period, setPeriod] = useState<SlaPeriod>(a?.period ?? "month")
  const [tz, setTz] = useState(a?.timezone ?? "")
  const [status, setStatus] = useState(a?.status ?? "active")
  const [effective, setEffective] = useState(a?.effective_from ?? "")
  const [allDay, setAllDay] = useState(
    !a || Object.keys(a.service_hours ?? {}).length === 0
  )
  const [hours, setHours] = useState<Hours>(() => hoursFrom(a))
  const [calendar, setCalendar] = useState<string | null>(
    a?.holiday_calendar ?? null
  )
  const [degraded, setDegraded] = useState(a?.count_degraded_as ?? "up")
  // Until it changes by itself the form shows what it will be; only a choice
  // made here is sent.
  const waits = agreement?.stale_down_from ?? null
  const [stale, setStale] = useState(
    waits ? "down" : (a?.count_stale_as ?? "down")
  )
  const [unknown, setUnknown] = useState(a?.count_unknown_as ?? "unmeasured")
  const [maint, setMaint] = useState(a?.exclude_maintenance ?? true)
  const [grace, setGrace] = useState(String(a?.min_outage_seconds ?? 0))
  const [aggregation, setAggregation] = useState(a?.aggregation ?? "mean")
  const [channels, setChannels] = useState<string[]>(a?.notify_channels ?? [])
  const [burn, setBurn] = useState(
    a?.alert_burn_rate != null ? String(a.alert_burn_rate) : ""
  )
  const [burnRules, setBurnRules] = useState<SlaBurnRule[]>(
    a?.burn_alerts?.length ? a.burn_alerts : DEFAULT_BURN_RULES
  )
  const [coverageAlert, setCoverageAlert] = useState(
    a?.alert_coverage_pct ?? ""
  )
  const [objectives, setObjectives] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      Object.entries(a?.latency_objectives ?? {}).map(([k, v]) => [
        k,
        String(v),
      ])
    )
  )
  const [slos, setSlos] = useState<SlaObjective[]>(a?.objectives ?? [])
  const [slosInState, setSlosInState] = useState(
    a?.objectives_in_state ?? false
  )
  const [recipients, setRecipients] = useState(
    (a?.report_recipients ?? []).join("\n")
  )
  const [reportFormat, setReportFormat] = useState(a?.report_format ?? "pdf")
  // Credits are money: without view_credits they are neither shown nor sent.
  const { canDo } = useMe()
  const money = canDo("slaagreement", "view_credits")
  const [tiers, setTiers] = useState<SlaCreditTier[]>(a?.credit_tiers ?? [])
  const [fee, setFee] = useState(a?.period_fee ?? "")
  const [currency, setCurrency] = useState(a?.currency ?? "")
  const [tier, setTier] = useState<string | null>(agreement?.template ?? null)
  const templateList = useSlaTemplates(!asTemplate)
  // Picking a template on a new agreement fills the form with its rules.
  const applyTier = (id: string | null) => {
    setTier(id)
    const t = templateList.data?.results.find((x) => x.id === id)
    if (!t || agreement) return
    setTarget(t.target_pct)
    setWarning(t.warning_pct ?? "")
    setPeriod(t.period)
    setTz(t.timezone)
    setAllDay(Object.keys(t.service_hours).length === 0)
    setHours(hoursFrom(t))
    setCalendar(t.holiday_calendar)
    setDegraded(t.count_degraded_as)
    setStale(t.count_stale_as)
    setUnknown(t.count_unknown_as)
    setMaint(t.exclude_maintenance)
    setGrace(String(t.min_outage_seconds))
    setAggregation(t.aggregation)
    setSlos(t.objectives)
    setSlosInState(t.objectives_in_state)
    if (t.credit_tiers) setTiers(t.credit_tiers)
    if (t.period_fee !== undefined) setFee(t.period_fee ?? "")
    if (t.currency !== undefined) setCurrency(t.currency)
  }

  const contacts = useQuery({
    queryKey: ["contacts-picker"],
    queryFn: () =>
      apiAll<{ id: string; name: string }>("/api/contacts/?picker=1"),
    staleTime: 5 * 60_000,
  })
  const channelList = useQuery({
    queryKey: ["notification-channels", "sla"],
    queryFn: () =>
      api<Paginated<{ id: string; name: string; kind: string }>>(
        "/api/monitoring/channels/?page_size=200"
      ),
  })
  const siteOptions = useQuery({
    queryKey: ["sites", "sla-picker"],
    queryFn: () => apiAll<{ id: string; name: string }>("/api/sites/?picker=1"),
    enabled: providedFor === "sites",
    staleTime: 5 * 60_000,
  })
  const calendars = useQuery({
    queryKey: ["holiday-calendars"],
    queryFn: () =>
      api<Paginated<HolidayCalendar>>(
        "/api/monitoring/holiday-calendars/?page_size=200"
      ),
  })

  const save = useMutation({
    mutationFn: () => {
      reset()
      const service_hours = allDay
        ? {}
        : Object.fromEntries(
            DAYS.filter(([d]) => hours[d].on).map(([d]) => [
              d,
              [[hours[d].from, hours[d].to]],
            ])
          )
      const rules = {
        name: name.trim(),
        description,
        target_pct: target,
        warning_pct: warning || null,
        period,
        timezone: tz.trim(),
        service_hours,
        holiday_calendar: calendar,
        count_degraded_as: degraded,
        ...(!waits
          ? { count_stale_as: stale }
          : stale === "unmeasured"
            ? { count_stale_as: stale, stale_down_from: null }
            : {}),
        count_unknown_as: unknown,
        exclude_maintenance: maint,
        min_outage_seconds: Number(grace) || 0,
        aggregation,
        objectives: slos,
        objectives_in_state: slosInState,
        ...(money
          ? {
              credit_tiers: tiers,
              period_fee: fee === "" ? null : fee,
              currency: currency.trim(),
            }
          : {}),
      }
      if (asTemplate)
        return saveObject<{ id: string }>({
          objectType: "monitoring.slatemplate",
          endpoint: "/api/monitoring/sla-templates/",
          id: editing?.id,
          base: opened,
          payload: rules,
        })
      return saveObject<SlaAgreement>({
        objectType: "monitoring.slaagreement",
        endpoint: "/api/monitoring/sla-agreements/",
        id: editing?.id,
        base: opened,
        payload: {
          ...rules,
          template: tier,
          provided_for: providedFor,
          sites: providedFor === "sites" ? sites : [],
          customer: providedFor === "contact" ? customer : null,
          customer_name: providedFor === "name" ? customerName.trim() : "",
          status,
          effective_from: effective || null,
          notify_channels: channels,
          alert_burn_rate: burn ? Number(burn) : null,
          burn_alerts: burnRules,
          alert_coverage_pct: coverageAlert || null,
          latency_objectives: Object.fromEntries(
            Object.entries(objectives)
              .filter(([, v]) => v.trim() !== "")
              .map(([k, v]) => [k, Number(v)])
          ),
          report_recipients: recipients
            .split(/[\s,]+/)
            .map((x) => x.trim())
            .filter(Boolean),
          report_format: reportFormat,
        },
      })
    },
    onSuccess: (saved) => {
      toast.success(editing ? `Updated ${name}` : `Created ${name}`)
      qc.invalidateQueries({
        queryKey: asTemplate ? ["sla-templates"] : ["sla-agreements"],
      })
      qc.invalidateQueries({
        queryKey: asTemplate ? ["sla-template"] : ["sla-agreement"],
      })
      if (!asTemplate) qc.invalidateQueries({ queryKey: ["sla-revisions"] })
      onSaved(saved)
    },
    onError: (err) => {
      const msg = handleApiError(err)
      if (msg) toast.error(msg)
    },
  })

  const setDay = (d: string, patch: Partial<Hours[string]>) =>
    setHours((h) => ({ ...h, [d]: { ...h[d], ...patch } }))

  return (
    <form
      className="@container grid gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <FormColumns>
        <FormColumn>
          <FormSection title={asTemplate ? "Template" : "Agreement"} card>
            <FormText
              label="Name"
              value={name}
              onChange={setName}
              required
              placeholder={asTemplate ? "Gold" : "Gold - data centre"}
              error={fieldErrors.name}
            />
            {!asTemplate && (templateList.data?.results.length ?? 0) > 0 && (
              <FormCombobox
                label="Template"
                value={tier}
                onChange={applyTier}
                options={(templateList.data?.results ?? []).map((t) => ({
                  value: t.id,
                  label: t.name,
                }))}
                noneLabel="None"
                placeholder="None"
                info={
                  agreement
                    ? "Sync on the agreement's page copies the template's rules in."
                    : "Fills the form with the template's rules."
                }
                error={fieldErrors.template}
              />
            )}
            {!asTemplate && (
              <div className="grid gap-3 @md:grid-cols-2">
                <FormSelect
                  label="Provided for"
                  value={providedFor}
                  onChange={(v) => setProvidedFor(v as typeof providedFor)}
                  options={[
                    { value: "tenant", label: "This tenant" },
                    { value: "sites", label: "Sites" },
                    { value: "contact", label: "A contact" },
                    { value: "name", label: "A name" },
                  ]}
                  info="Who the promise is made to. Often the tenant itself; or some of its sites or locations; or a contact or a name outside Danbyte."
                  error={fieldErrors.provided_for}
                />
                {providedFor === "contact" && (
                  <FormCombobox
                    label="Contact"
                    required
                    value={customer}
                    onChange={setCustomer}
                    options={(contacts.data?.results ?? []).map((c) => ({
                      value: c.id,
                      label: c.name,
                    }))}
                    placeholder={
                      a?.customer_detail?.hidden
                        ? a.customer_detail.name
                        : "Pick a contact"
                    }
                    searchPlaceholder="Search contacts…"
                    emptyText="No contacts."
                    error={fieldErrors.customer}
                  />
                )}
                {providedFor === "name" && (
                  <FormText
                    label="Name"
                    required
                    value={customerName}
                    onChange={setCustomerName}
                    placeholder="Acme A/S"
                    error={fieldErrors.customer_name}
                  />
                )}
              </div>
            )}
            {!asTemplate && providedFor === "sites" && (
              <Field label="Sites" required error={fieldErrors.sites}>
                <CheckList
                  options={(siteOptions.data?.results ?? []).map((o) => ({
                    value: o.id,
                    label: o.name,
                  }))}
                  value={sites}
                  onChange={setSites}
                  className="max-h-40"
                  empty="No sites."
                />
              </Field>
            )}
            <FormTextarea
              label="Description"
              value={description}
              onChange={setDescription}
              rows={2}
              error={fieldErrors.description}
            />
            {!asTemplate && (
              <FormSelect
                label="Status"
                value={status}
                onChange={(v) => setStatus(v as typeof status)}
                options={[
                  { value: "active", label: "Active" },
                  { value: "draft", label: "Draft" },
                  { value: "archived", label: "Archived" },
                ]}
                info="Only active agreements are computed. Archived ones keep their history."
                error={fieldErrors.status}
              />
            )}
          </FormSection>

          <FormSection title="Target" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormText
                label="Target"
                type="number"
                value={target}
                onChange={setTarget}
                required
                inputMode="decimal"
                info="Availability promised over the period, in percent."
                error={fieldErrors.target_pct}
              />
              <FormText
                label="At risk below"
                type="number"
                value={warning}
                onChange={setWarning}
                inputMode="decimal"
                info="Empty: at risk once three quarters of the error budget is spent."
                error={fieldErrors.warning_pct}
              />
              <FormSelect
                label="Period"
                value={period}
                onChange={(v) => setPeriod(v as SlaPeriod)}
                options={Object.entries(PERIOD_LABEL).map(([value, label]) => ({
                  value,
                  label,
                }))}
                error={fieldErrors.period}
              />
              {!asTemplate && (
                <FormDate
                  label="Counts from"
                  value={effective}
                  onChange={setEffective}
                  info="Nothing before this date is computed."
                  error={fieldErrors.effective_from}
                />
              )}
            </div>
          </FormSection>
        </FormColumn>

        <FormColumn>
          <FormSection title="Service hours" card>
            <FormCheckbox
              label="Around the clock"
              checked={allDay}
              onChange={setAllDay}
            />
            {!allDay && (
              <div className="grid gap-1.5">
                {DAYS.map(([d, label]) => (
                  <div key={d} className="flex items-center gap-2 text-[13px]">
                    <label className="flex w-32 items-center gap-2">
                      <Checkbox
                        checked={hours[d].on}
                        onCheckedChange={(v) => setDay(d, { on: v === true })}
                      />
                      {label}
                    </label>
                    <FromTo
                      kind="time"
                      label={label}
                      from={hours[d].from}
                      to={hours[d].to}
                      disabled={!hours[d].on}
                      onChange={(from, to) => setDay(d, { from, to })}
                      clearable={false}
                      pickerClassName="h-8 w-28"
                    />
                  </div>
                ))}
                {fieldErrors.service_hours && (
                  <p className="text-xs text-destructive">
                    {fieldErrors.service_hours}
                  </p>
                )}
              </div>
            )}
            <div className="grid gap-3 @md:grid-cols-2">
              <FormCombobox
                label="Holidays"
                value={calendar}
                onChange={setCalendar}
                options={(calendars.data?.results ?? []).map((c) => ({
                  value: c.id,
                  label: c.name,
                }))}
                noneLabel="None"
                placeholder="Pick a calendar"
                emptyText="No holiday calendars yet."
                info="Days in the calendar are not measured."
                error={fieldErrors.holiday_calendar}
              />
              <FormText
                label="Time zone"
                value={tz}
                onChange={setTz}
                placeholder="Europe/Copenhagen"
                info="Periods and service hours are read in this zone. Empty: the tenant's."
                error={fieldErrors.timezone}
              />
            </div>
          </FormSection>

          <FormSection title="Counting" card>
            <div className="grid gap-3 @md:grid-cols-2">
              <FormSelect
                label="Degraded counts as"
                value={degraded}
                onChange={(v) => setDegraded(v as typeof degraded)}
                options={[
                  { value: "up", label: "Up" },
                  { value: "down", label: "Down" },
                ]}
              />
              <FormSelect
                label="Down for long counts as"
                value={stale}
                onChange={(v) => setStale(v as typeof stale)}
                options={[
                  { value: "down", label: "Down" },
                  { value: "unmeasured", label: "Not measured" },
                ]}
                hint={
                  stale === "unmeasured"
                    ? "A host that is down for long stops counting."
                    : waits
                      ? `From ${formatDate(waits)}. Not measured until then.`
                      : undefined
                }
                info="Down for long is the status Stale: a host that failed its checks many times in a row."
              />
              <FormSelect
                label="Unknown counts as"
                value={unknown}
                onChange={(v) => setUnknown(v as typeof unknown)}
                options={[
                  { value: "unmeasured", label: "Not measured" },
                  { value: "down", label: "Down" },
                ]}
              />
              <FormSelect
                label="Members combine as"
                value={aggregation}
                onChange={(v) => setAggregation(v as typeof aggregation)}
                options={[
                  { value: "mean", label: "Average" },
                  { value: "worst", label: "Worst member" },
                  { value: "all", label: "All must be up" },
                ]}
              />
              <Field
                label="Ignore outages under"
                info="Shorter outages count as up. Seconds."
                error={fieldErrors.min_outage_seconds}
              >
                <Input
                  type="number"
                  min={0}
                  value={grace}
                  onChange={(e) => setGrace(e.target.value)}
                />
              </Field>
            </div>
            <FormCheckbox
              label="Exclude planned maintenance"
              checked={maint}
              onChange={setMaint}
              info="Confirmed maintenance events on a member's device do not count."
            />
          </FormSection>
        </FormColumn>
      </FormColumns>
      <FormSection title="Latency objectives" card>
        <div className="grid gap-3">
          <Field
            label="Objectives"
            info="A share of probes that must answer within a time, such as 99 % of ICMP within 20 ms. Each has its own budget."
            error={fieldErrors.objectives}
          >
            <ObjectivesEditor value={slos} onChange={setSlos} />
          </Field>
          <FormCheckbox
            label="Objectives count in the state"
            checked={slosInState}
            onChange={setSlosInState}
            info="On: a missed objective makes the agreement at risk or breached. Off: objectives are reported and alerted on, and the state is availability's."
          />
        </div>
      </FormSection>
      {money && (
        <FormSection title="Service credits" card>
          <div className="grid gap-4 @3xl:grid-cols-2">
            <Field
              label="Tiers"
              info="Below an availability, the customer is owed this share of the period's fee. The lowest tier met wins."
              error={fieldErrors.credit_tiers}
            >
              <CreditTiersEditor value={tiers} onChange={setTiers} />
            </Field>
            <div className="grid content-start gap-3 @md:grid-cols-2">
              <FormText
                label="Fee per period"
                type="number"
                inputMode="decimal"
                value={fee}
                onChange={setFee}
                placeholder="0.00"
                info="What one period of the service costs. Empty: credits are a percentage only."
                error={fieldErrors.period_fee}
              />
              <FormText
                label="Currency"
                value={currency}
                onChange={setCurrency}
                placeholder="DKK"
                error={fieldErrors.currency}
              />
            </div>
          </div>
        </FormSection>
      )}
      {!asTemplate && (
        <FormSection title="Alerts and reports" card>
          <div className="grid gap-4 @3xl:grid-cols-2">
            <div className="grid gap-3">
              <Field
                label="Alert channels"
                info="At risk, breached, coverage low and a missed latency objective - each at most once per period. Burn-rate alerts when they start and stop."
                error={fieldErrors.notify_channels}
              >
                <CheckList
                  options={(channelList.data?.results ?? []).map((c) => ({
                    value: c.id,
                    label: c.name,
                    hint: c.kind,
                  }))}
                  value={channels}
                  onChange={setChannels}
                  className="max-h-32"
                  empty="No notification channels yet."
                />
              </Field>
              <Field
                label="Burn-rate alerts"
                info="Alert while the budget burns this many times faster than the target allows, over both windows. The long window proves it is real, the short one that it is still happening."
                error={fieldErrors.burn_alerts}
              >
                <BurnRulesEditor value={burnRules} onChange={setBurnRules} />
              </Field>
              <div className="grid gap-3 @md:grid-cols-2">
                <FormText
                  label="At risk above burn rate"
                  type="number"
                  inputMode="decimal"
                  value={burn}
                  onChange={setBurn}
                  placeholder="2"
                  info="How many times faster than time passes the budget may burn. 1 spends it exactly by the period's end."
                  error={fieldErrors.alert_burn_rate}
                />
                <FormText
                  label="Coverage alert below"
                  type="number"
                  inputMode="decimal"
                  value={coverageAlert}
                  onChange={setCoverageAlert}
                  placeholder="90"
                  info="Alert when less of the service time than this, in percent, was measured."
                  error={fieldErrors.alert_coverage_pct}
                />
              </div>
              <Field
                label="p95 latency alert"
                info="p95 per check kind, in ms, over the period. Above it sends an alert; it never lowers availability."
                error={fieldErrors.latency_objectives}
              >
                <div className="grid grid-cols-2 gap-2 @md:grid-cols-4">
                  {["icmp", "tcp", "http", "ssh"].map((kind) => (
                    <label key={kind} className="grid gap-1 text-xs">
                      <span className="font-mono text-muted-foreground uppercase">
                        {kind}
                      </span>
                      <Input
                        type="number"
                        min={0}
                        value={objectives[kind] ?? ""}
                        onChange={(e) =>
                          setObjectives((o) => ({
                            ...o,
                            [kind]: e.target.value,
                          }))
                        }
                        aria-label={`${kind} p95 objective`}
                      />
                    </label>
                  ))}
                </div>
              </Field>
            </div>
            <div className="grid gap-3">
              <FormTextarea
                label="Report recipients"
                value={recipients}
                onChange={setRecipients}
                rows={4}
                placeholder={"noc@example.com\ncustomer@example.com"}
                info="Each period's report is emailed here when the period freezes, seven days after it ends."
                error={fieldErrors.report_recipients}
              />
              <FormSelect
                label="Report as"
                value={reportFormat}
                onChange={(v) => setReportFormat(v as typeof reportFormat)}
                options={[
                  { value: "pdf", label: "PDF" },
                  { value: "csv", label: "CSV" },
                  { value: "both", label: "PDF and CSV" },
                ]}
              />
            </div>
          </div>
        </FormSection>
      )}
      <FormFooter
        onCancel={onCancel}
        submitting={save.isPending}
        submitLabel={
          editing ? "Save" : asTemplate ? "Create template" : "Create agreement"
        }
      />
    </form>
  )
}
