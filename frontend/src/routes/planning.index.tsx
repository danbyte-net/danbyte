import { useCallback, useMemo, useState } from "react"
import { createFileRoute } from "@tanstack/react-router"
import { useQuery } from "@tanstack/react-query"

import type { PlannedKind, PlannedPage } from "@/lib/api"
import { apiAll } from "@/lib/api-all"
import { useMe } from "@/lib/use-me"
import {
  useListSearch,
  useSearchWriter,
  useUrlSet,
  toggled,
} from "@/lib/url-filters"
import { ListPageShell } from "@/components/list-page-shell"
import {
  FacetGroup,
  FacetHeading,
  FilterRail,
  type FacetOption,
} from "@/components/filter-rail"
import { Combobox } from "@/components/ui/combobox"
import { FromTo } from "@/components/ui/from-to"
import { Switch } from "@/components/ui/switch"
import { PersonPicker } from "@/components/person-picker"
import { PlannedTable } from "@/components/planning/planned-list"
import { PlanningNav } from "@/components/planning/planning-nav"
import { PLANNED_KIND_LABEL } from "@/components/columns/planned-columns"

// Organization > Planning opens here: everything planned, one list by date,
// late first (docs/features/planning.md#planned).

export const Route = createFileRoute("/planning/")({
  component: PlannedPage,
})

const KINDS: PlannedKind[] = ["change", "delivery", "maintenance", "task"]

function useUrlValue(key: string): [string, (v: string) => void] {
  const search = useListSearch()
  const write = useSearchWriter()
  const raw = search[key]
  const value = typeof raw === "string" ? raw : raw == null ? "" : String(raw)
  const set = useCallback(
    (v: string) => write((prev) => ({ ...prev, [key]: v || undefined })),
    [key, write]
  )
  return [value, set]
}

function PlannedPage() {
  const { canDo } = useMe()
  const [kinds, setKinds] = useUrlSet("kind")
  const [site, setSite] = useUrlValue("site")
  const [person, setPerson] = useUrlValue("person")
  const [start, setStart] = useUrlValue("start")
  const [end, setEnd] = useUrlValue("end")
  const [late, setLate] = useUrlValue("late")
  const [data, setData] = useState<PlannedPage | undefined>()

  const sites = useQuery({
    queryKey: ["sites-picker"],
    queryFn: () => apiAll<{ id: string; name: string }>("/api/sites/?picker=1"),
    enabled: canDo("site", "view"),
    staleTime: 5 * 60_000,
  })

  const params = useMemo(
    () => ({
      kind: [...kinds].join(",") || undefined,
      site: site || undefined,
      person: person || undefined,
      start: start || undefined,
      end: end || undefined,
      late: late ? "1" : undefined,
    }),
    [kinds, site, person, start, end, late]
  )

  const kindOptions: FacetOption[] = KINDS.map((k) => ({
    value: k,
    label: PLANNED_KIND_LABEL[k],
    count: data?.kinds[k] ?? 0,
  }))

  return (
    <ListPageShell
      title="Planning"
      count={data?.count}
      actions={<PlanningNav value="planned" />}
      rail={
        <FilterRail
          active={
            [kinds.size > 0, !!late, !!site, !!person, !!(start || end)].filter(
              Boolean
            ).length
          }
          onClear={() => {
            setKinds(new Set())
            setLate("")
            setSite("")
            setPerson("")
            setStart("")
            setEnd("")
          }}
        >
          <FacetGroup
            label="Kind"
            options={kindOptions}
            selected={kinds}
            onToggle={(v) => setKinds((s) => toggled(s, v))}
          />
          <div>
            <FacetHeading
              label="Late"
              onClear={late ? () => setLate("") : undefined}
            />
            <label className="flex items-center gap-2 text-[13px] whitespace-nowrap">
              <Switch
                checked={!!late}
                onCheckedChange={(v) => setLate(v ? "1" : "")}
              />
              Late only
              {data ? (
                <span className="num ml-auto text-[11px] text-muted-foreground">
                  {data.late}
                </span>
              ) : null}
            </label>
          </div>
          <div>
            <FacetHeading
              label="Site"
              onClear={site ? () => setSite("") : undefined}
            />
            <Combobox
              aria-label="Site"
              value={site || null}
              onChange={(v) => setSite(v ?? "")}
              noneLabel="All sites"
              options={(sites.data?.results ?? []).map((s) => ({
                value: s.id,
                label: s.name,
              }))}
              searchPlaceholder="Search sites…"
              emptyText="No sites."
            />
          </div>
          <div>
            <FacetHeading
              label="Person"
              onClear={person ? () => setPerson("") : undefined}
            />
            <PersonPicker
              label="Person"
              labelHidden
              value={person === "me" ? null : person || null}
              onChange={(v) => setPerson(v ?? "")}
              noneLabel="Anyone"
            />
            <button
              type="button"
              className="link mt-1 text-[12px]"
              onClick={() => setPerson(person === "me" ? "" : "me")}
            >
              {person === "me" ? "Anyone" : "Me"}
            </button>
          </div>
          <div>
            <FacetHeading
              label="Date"
              onClear={
                start || end
                  ? () => {
                      setStart("")
                      setEnd("")
                    }
                  : undefined
              }
            />
            <FromTo
              kind="date"
              label="Date"
              keepLength={false}
              stacked
              from={start}
              to={end}
              onChange={(from, to) => {
                if (from !== start) setStart(from)
                if (to !== end) setEnd(to)
              }}
              fromPlaceholder="From"
              toPlaceholder="To"
            />
          </div>
        </FilterRail>
      }
    >
      <PlannedTable
        params={params}
        selection
        tableId="planned"
        onPage={setData}
      />
    </ListPageShell>
  )
}
