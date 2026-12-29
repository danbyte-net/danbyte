import { useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { ChevronDown } from "lucide-react"

import { api, ApiError } from "@/lib/api"
import type { ConfigFound } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { DevicePicker } from "@/components/device-picker"
import {
  Field,
  FormCheckbox,
  FormSelect,
  FormText,
  FormTextarea,
} from "@/components/forms"
import { SegmentedTabs } from "@/components/segmented-tabs"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { VMPicker } from "@/components/vm-picker"

import { OBJECT_TYPE_LABEL } from "./compliance-shared"
import { ConfigSource, ConfigState, FoundLines } from "./config-lines"

/** What a configuration check asks, named as the API has it. */
export interface ConfigFields {
  config_has: string
  config_has_not: string
  config_block: string
  config_block_if: string
  config_regex: boolean
}
export const CONFIG_KEYS = [
  "config_has",
  "config_has_not",
  "config_block",
  "config_block_if",
  "config_regex",
] as const

export const configFields = (r?: Partial<ConfigFields>): ConfigFields => ({
  config_has: r?.config_has ?? "",
  config_has_not: r?.config_has_not ?? "",
  config_block: r?.config_block ?? "",
  config_block_if: r?.config_block_if ?? "",
  config_regex: r?.config_regex ?? false,
})

const LOOK_IN = [
  { value: "whole", label: "The whole configuration" },
  { value: "block", label: "Each block" },
]

/** The lines, side by side; blocks and patterns wait behind More. */
export function ConfigCheckFields({
  value: v,
  onChange,
  errors,
  disabled,
}: {
  value: ConfigFields
  onChange: (v: ConfigFields) => void
  errors: Record<string, string | undefined>
  disabled?: boolean
}) {
  const set = (patch: Partial<ConfigFields>) => onChange({ ...v, ...patch })
  const [picked, setPicked] = useState(false)
  const byBlock = picked || !!v.config_block || !!v.config_block_if
  const [asked, setOpen] = useState(false)
  const open =
    asked ||
    byBlock ||
    v.config_regex ||
    !!errors.config_block ||
    !!errors.config_block_if
  return (
    <div className="space-y-3">
      <div className="grid gap-3 @2xl:grid-cols-2">
        <FormTextarea
          label="Must have these lines"
          info="Paste them as the device shows them. * is any text. Write * for a password or key."
          mono
          rows={9}
          value={v.config_has}
          onChange={(x) => set({ config_has: x })}
          placeholder={
            "ntp server 192.0.2.1\nline vty 0 4\n transport input ssh"
          }
          error={errors.config_has}
          disabled={disabled}
        />
        <FormTextarea
          label="Must not have these lines"
          info="A line that you ask for under Must have is fine."
          mono
          rows={9}
          value={v.config_has_not}
          onChange={(x) => set({ config_has_not: x })}
          placeholder={"ip http server\nsnmp-server community public*"}
          error={errors.config_has_not}
          disabled={disabled}
        />
      </div>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        className="-ml-2 h-7 gap-1 text-muted-foreground"
        aria-expanded={open}
        // What is in use stays in sight.
        disabled={open && !asked}
        onClick={() => setOpen(!asked)}
      >
        Blocks and patterns
        <ChevronDown
          className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`}
        />
      </Button>
      {open && (
        <div className="space-y-3">
          <div className="grid gap-3 @2xl:grid-cols-3">
            <FormSelect
              label="Look in"
              value={byBlock ? "block" : "whole"}
              onChange={(x) => {
                setPicked(x === "block")
                setOpen(true)
                if (x !== "block")
                  set({ config_block: "", config_block_if: "" })
              }}
              options={LOOK_IN}
              disabled={disabled}
            />
            {byBlock && (
              <>
                <FormText
                  label="Blocks that start with"
                  required
                  mono
                  value={v.config_block}
                  onChange={(x) => {
                    setPicked(true)
                    set({ config_block: x })
                  }}
                  placeholder="interface GigabitEthernet*"
                  error={errors.config_block}
                  disabled={disabled}
                />
                <FormText
                  label="Only blocks that have"
                  mono
                  value={v.config_block_if}
                  onChange={(x) => {
                    setPicked(true)
                    set({ config_block_if: x })
                  }}
                  placeholder="switchport mode access"
                  error={errors.config_block_if}
                  disabled={disabled}
                />
              </>
            )}
          </div>
          <FormCheckbox
            label="Lines are patterns"
            info="Python patterns. Each pattern must fit a whole line. Use .*telnet.* for a part."
            checked={v.config_regex}
            onChange={(x) => {
              setOpen(true)
              set({ config_regex: x })
            }}
            disabled={disabled}
          />
        </div>
      )}
    </div>
  )
}

/** Reads one device now and says what the rule finds. Nothing is saved. */
export function TryOnDevice({
  body,
  types,
  first,
  onProblem,
}: {
  body: Record<string, unknown>
  types: string[]
  /** Per type, the first in scope that has a configuration. */
  first: Record<string, string | undefined>
  /** What the server says is wrong with the rule. */
  onProblem: (e: ApiError) => void
}) {
  const [type, setType] = useState(types[0])
  const t = types.includes(type) ? type : types[0]
  const [picked, setPicked] = useState<Record<string, string | null>>({})
  const id = t in picked ? picked[t] : (first[t] ?? null)
  // An answer is about the rule and the device it was asked for.
  const asked = JSON.stringify([body, t, id])
  const run = useMutation({
    mutationFn: (_asked: string) =>
      api<ConfigFound>("/api/compliance-rules/try-config/", {
        method: "POST",
        body: JSON.stringify({ rule: body, object_type: t, object_id: id }),
      }),
    onError: (e) =>
      e instanceof ApiError && e.status === 400
        ? onProblem(e)
        : apiErrorToast(e),
  })
  const found = run.variables === asked ? run.data : undefined
  const Picker = t === "virtualmachine" ? VMPicker : DevicePicker
  const empty =
    !String(body.config_has).trim() && !String(body.config_has_not).trim()

  return (
    <div className="space-y-3 border-t border-border pt-3">
      <div className="flex flex-wrap items-end gap-2">
        {types.length > 1 && (
          <Field label="Type" group>
            <SegmentedTabs
              value={t}
              onValueChange={setType}
              items={types.map((x) => ({
                value: x,
                label: OBJECT_TYPE_LABEL[x] ?? x,
              }))}
            />
          </Field>
        )}
        <div className="w-80">
          <Picker
            label={
              t === "virtualmachine"
                ? "Try it on a virtual machine"
                : "Try it on a device"
            }
            value={id}
            onChange={(v) => setPicked((p) => ({ ...p, [t]: v }))}
          />
        </div>
        <Button
          type="button"
          variant="outline"
          disabled={!id || empty || run.isPending}
          onClick={() => run.mutate(asked)}
        >
          {run.isPending ? "Trying…" : "Try"}
        </Button>
      </div>
      {found && (
        <div className="space-y-3" role="status">
          <p className="flex flex-wrap items-center gap-2 text-[13px]">
            <ConfigState state={found.state} />
            {found.detail && <span>{found.detail}</span>}
            <span className="text-muted-foreground">
              <ConfigSource source={found.source} at={found.config_at} />
            </span>
            {found.in_scope === false && (
              <Badge variant="outline">Not in scope</Badge>
            )}
          </p>
          <FoundLines found={found} patterns={!!body.config_regex} />
        </div>
      )}
    </div>
  )
}
