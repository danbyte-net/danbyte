import { useState } from "react"
import { Link } from "@tanstack/react-router"

import type {
  CatalystBay,
  CatalystBayLine,
  CatalystModuleModel,
  CatalystModuleType,
} from "@/lib/api"
import { FormCombobox } from "@/components/forms"
import { Button } from "@/components/ui/button"
import { Section } from "@/components/ui/section"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

// Which module goes in which bay: once per device model on an accept, and per
// bay on a single change.

/** Device type → bay line → the module type picked, "" for empty. */
export type ModuleChoices = Partial<
  Record<string, Partial<Record<string, string>>>
>

/** Each device as its own ports suggest. */
const AS_SUGGESTED = "*"
const SHOWN = 3

const SOURCE = {
  likely: "Likely",
  only: "Only fit",
  before: "Remembered",
} as const

/** What a line starts with: a remembered choice or the one that fits, else
 * what the ports suggest. Power supplies start empty. */
function startOf(line: CatalystBayLine): string {
  if (line.chosen !== null) return line.chosen
  if (line.likely.length === 0) return ""
  const [first] = line.likely
  return line.likely.length === 1 && first.count === line.open
    ? first.id
    : AS_SUGGESTED
}

export function startChoices(models: CatalystModuleModel[]): ModuleChoices {
  return Object.fromEntries(
    models.map((m) => [
      m.device_type.id,
      Object.fromEntries(m.bays.map((b) => [b.label, startOf(b)])),
    ])
  )
}

/** The choices as the API takes them: per bay, and without the bays that are
 * left to what each device's ports suggest. */
export function choicesBody(
  models: CatalystModuleModel[],
  choices: ModuleChoices
): Record<string, Record<string, string>> {
  return Object.fromEntries(
    models.map((m) => [
      m.device_type.id,
      Object.fromEntries(
        m.bays
          .filter((b) => b.open > 0)
          .flatMap((b) => {
            const pick = choices[m.device_type.id]?.[b.label] ?? ""
            return pick === AS_SUGGESTED
              ? []
              : b.bays.map((name) => [name, pick] as const)
          })
      ),
    ])
  )
}

const counted = (types: (CatalystModuleType & { count: number })[]) =>
  types.map((t) => `${t.name} on ${t.count.toLocaleString()}`).join(", ")

function FindLink({ find }: { find: string }) {
  if (!find) return <span className="text-muted-foreground">No type fits</span>
  return (
    <Link
      to="/settings/device-library/browse"
      search={{ find }}
      className="link text-xs whitespace-nowrap"
    >
      Find {find} in the library
    </Link>
  )
}

const options = (types: CatalystModuleType[]) =>
  types.map((t) => ({ value: t.id, label: t.name }))

/** One table per device model, the ones with most devices first. */
export function ModuleModels({
  models,
  value,
  onChange,
}: {
  models: CatalystModuleModel[]
  value: ModuleChoices
  onChange: (v: ModuleChoices) => void
}) {
  const [all, setAll] = useState(false)
  const shown = all ? models : models.slice(0, SHOWN)
  return (
    <div className="space-y-5">
      {shown.map((m) => (
        <Section
          key={m.device_type.id}
          title={m.device_type.name}
          badge={
            <span className="num text-xs text-muted-foreground">
              {m.devices.toLocaleString()}{" "}
              {m.devices === 1 ? "device" : "devices"}
            </span>
          }
        >
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-40">Bay</TableHead>
                <TableHead>Known</TableHead>
                <TableHead className="w-80">Module for the rest</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {m.bays.map((b) => (
                <BayLine
                  key={b.label}
                  line={b}
                  value={value[m.device_type.id]?.[b.label] ?? ""}
                  onChange={(v) =>
                    onChange({
                      ...value,
                      [m.device_type.id]: {
                        ...value[m.device_type.id],
                        [b.label]: v,
                      },
                    })
                  }
                />
              ))}
            </TableBody>
          </Table>
        </Section>
      ))}
      {models.length > SHOWN && (
        <Button variant="ghost" size="sm" onClick={() => setAll((a) => !a)}>
          {all ? "Show fewer" : `Show all ${models.length} models`}
        </Button>
      )}
    </div>
  )
}

function BayLine({
  line: b,
  value,
  onChange,
}: {
  line: CatalystBayLine
  value: string
  onChange: (v: string) => void
}) {
  const mixed =
    b.likely.length > 0 && startOf({ ...b, chosen: null }) === AS_SUGGESTED
  const known = [
    counted(b.found),
    mixed ? `Likely ${counted(b.likely)}` : "",
    b.unknown.length > 0 ? `No type for ${b.unknown.join(", ")}` : "",
  ].filter(Boolean)
  // Why the picker starts with what it does.
  const why =
    value === "" || value !== startOf(b)
      ? ""
      : b.chosen !== null
        ? b.source === "only" || b.source === "before"
          ? SOURCE[b.source]
          : ""
        : SOURCE.likely
  return (
    <TableRow>
      <TableCell className="font-medium whitespace-nowrap">{b.label}</TableCell>
      <TableCell className="text-xs whitespace-normal text-muted-foreground">
        {known.join(". ") || "-"}
      </TableCell>
      <TableCell>
        {b.open === 0 ? (
          <span className="text-muted-foreground">-</span>
        ) : b.options.length === 0 ? (
          <FindLink find={b.find} />
        ) : (
          <div className="flex items-center gap-2">
            <div className="w-52 shrink-0">
              <FormCombobox
                label={`Module for ${b.label}`}
                labelHidden
                value={value || null}
                onChange={(v) => onChange(v ?? "")}
                noneLabel="Leave empty"
                placeholder="Leave empty"
                options={[
                  ...(mixed
                    ? [
                        {
                          value: AS_SUGGESTED,
                          label: "As the ports say",
                        },
                      ]
                    : []),
                  ...options(b.options),
                ]}
              />
            </div>
            <span className="text-xs text-muted-foreground">
              {[
                why,
                `${b.open.toLocaleString()} ${b.open === 1 ? "device" : "devices"}`,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </div>
        )}
      </TableCell>
    </TableRow>
  )
}

/** What the bays of one device start with. */
export const startBays = (bays: CatalystBay[]) =>
  Object.fromEntries(bays.map((b) => [b.bay, b.type?.id ?? ""]))

/** The empty bays of one device, each with what was found. */
export function BayPicks({
  bays,
  value,
  disabled,
  onChange,
}: {
  bays: CatalystBay[]
  value: Record<string, string>
  disabled: boolean
  onChange: (v: Record<string, string>) => void
}) {
  return (
    <Section title="Modules">
      <div className="grid grid-cols-[auto_minmax(0,16rem)_minmax(0,1fr)] items-center gap-x-4 gap-y-1.5 text-xs">
        {bays.map((b) => {
          // A type found but not on the bay's list is still a choice.
          const types =
            b.type && !b.options.some((o) => o.id === b.type!.id)
              ? [b.type, ...b.options]
              : b.options
          const asFound = !!b.type && value[b.bay] === b.type.id
          return (
            <div key={b.bay} className="contents">
              <span className="font-medium whitespace-nowrap">{b.bay}</span>
              {types.length === 0 ? (
                <FindLink find={b.find} />
              ) : (
                <FormCombobox
                  label={`Module in ${b.bay}`}
                  labelHidden
                  value={value[b.bay] || null}
                  disabled={disabled}
                  onChange={(v) => onChange({ ...value, [b.bay]: v ?? "" })}
                  noneLabel="Empty"
                  placeholder="Empty"
                  options={options(types)}
                />
              )}
              <span className="truncate text-muted-foreground">
                {b.unknown
                  ? `No type for ${b.unknown}`
                  : asFound
                    ? [b.source_label, b.serial].filter(Boolean).join(" · ")
                    : ""}
              </span>
            </div>
          )
        })}
      </div>
    </Section>
  )
}
