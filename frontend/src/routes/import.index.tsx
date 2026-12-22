import { createFileRoute } from "@tanstack/react-router"
import { useMemo, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Upload, X } from "lucide-react"

import { api, backgroundRuns, ioFields } from "@/lib/api"
import type { IOTypeMeta } from "@/lib/api"
import { useMe } from "@/lib/use-me"
import { isRunActive } from "@/components/background-run"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { backgroundRunColumns } from "@/components/columns/background-run-columns"
import { DataTable } from "@/components/data-table"
import { Field, FormSelect } from "@/components/forms"
import type { SelectOption } from "@/components/forms"
import {
  ImportActions,
  ImportOutcome,
  sourceOf,
  useImport,
} from "@/components/import-steps"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

export const Route = createFileRoute("/import/")({ component: ImportPage })

type Format = "csv" | "json"

function ImportPage() {
  const { isLoading } = useMe()
  const [objectType, setObjectType] = useState<string | null>(null)
  const [format, setFormat] = useState<Format>("csv")
  const [content, setContent] = useState("")
  const [file, setFile] = useState<File | null>(null)
  const clear = () => {
    setContent("")
    setFile(null)
  }
  const job = useImport(objectType ?? "", clear)
  const fileRef = useRef<HTMLInputElement>(null)

  const types = useQuery({
    queryKey: ["io-types"],
    queryFn: () =>
      api<{ object_types: IOTypeMeta[] }>("/api/io/types/").then(
        (r) => r.object_types
      ),
    staleTime: 5 * 60_000,
  })
  const typeOptions = useMemo<SelectOption[]>(
    () =>
      (types.data ?? [])
        .filter((t) => t.can_import)
        .map((t) => ({ value: t.slug, label: `${t.label} (${t.group})` })),
    [types.data]
  )

  const fields = useQuery({
    queryKey: ["io-fields", objectType],
    queryFn: () => ioFields(objectType!),
    enabled: !!objectType,
    staleTime: 5 * 60_000,
  })

  const onFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]
    e.target.value = ""
    if (!f) return
    setFile(f)
    job.reset()
  }

  if (isLoading) return <Loading />

  const check = async () =>
    job.check(file ? await sourceOf(file) : { format, content })
  const ready = !!objectType && (!!file || content.trim().length > 0)

  const imported = job.run
    ? !job.run.dry_run
    : !!job.result && !job.result.dry_run

  return (
    <div className="flex-1 overflow-auto p-4 lg:p-6">
      <div className="grid max-w-3xl gap-4">
        <div className={file ? "grid" : "grid grid-cols-[1fr_auto] gap-3"}>
          <FormSelect
            label="Object type"
            value={objectType}
            onChange={(v) => {
              setObjectType(v)
              job.reset()
            }}
            options={typeOptions}
            placeholder="Pick a type"
          />
          {!file && (
            <FormSelect
              label="Format"
              value={format}
              onChange={(v) => setFormat((v as Format) ?? "csv")}
              options={[
                { value: "csv", label: "CSV" },
                { value: "json", label: "JSON" },
              ]}
            />
          )}
        </div>

        {objectType && fields.data && (
          <Field label="Available columns" hint="empty = match all / optional">
            <div className="flex flex-wrap gap-1">
              {fields.data.fields.map((f) => (
                <Badge
                  key={f.name}
                  variant={f.required ? "default" : "secondary"}
                  className="font-mono text-[10px]"
                  title={`${f.kind}${f.required ? " · required" : ""}`}
                >
                  {f.name}
                  {f.required && "*"}
                </Badge>
              ))}
            </div>
          </Field>
        )}

        <Field
          label="Data"
          hint={
            file
              ? undefined
              : format === "csv"
                ? "First row = column headers"
                : "A JSON array of objects"
          }
        >
          {file ? (
            <div className="flex h-9 items-center gap-2 rounded-md border border-input px-3 text-sm">
              <span className="min-w-0 flex-1 truncate">{file.name}</span>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label="Remove file"
                onClick={() => {
                  setFile(null)
                  job.reset()
                }}
              >
                <X />
              </Button>
            </div>
          ) : (
            <textarea
              value={content}
              onChange={(e) => {
                setContent(e.target.value)
                job.reset()
              }}
              rows={12}
              spellCheck={false}
              className="w-full rounded-md border border-input bg-transparent p-3 font-mono text-[12px] leading-relaxed outline-none focus-visible:ring-1 focus-visible:ring-ring"
              placeholder={
                format === "csv"
                  ? "name,slug,description\nAcme,acme,A provider"
                  : '[\n  { "name": "Acme", "slug": "acme" }\n]'
              }
            />
          )}
        </Field>

        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".csv,.json,.xlsx"
            className="hidden"
            onChange={onFile}
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => fileRef.current?.click()}
          >
            <Upload className="size-4" /> Upload file
          </Button>
          <div className="ml-auto flex items-center gap-2">
            {!job.source ? (
              <OutsideSet what="Imports">
                {(blocked) => (
                  <Button
                    size="sm"
                    onClick={() => void check()}
                    disabled={!ready || blocked}
                  >
                    Check
                  </Button>
                )}
              </OutsideSet>
            ) : (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  if (imported) clear()
                  job.reset()
                }}
              >
                {imported ? "New import" : "Back"}
              </Button>
            )}
            {job.source && <ImportActions job={job} />}
          </div>
        </div>

        <ImportOutcome job={job} />
      </div>
      <RecentRuns />
    </div>
  )
}

/** The imports and exports that ran by themselves, newest first. */
function RecentRuns() {
  const runs = useQuery({
    queryKey: ["background-runs"],
    queryFn: () => backgroundRuns(),
    refetchInterval: (q) => (q.state.data?.some(isRunActive) ? 2000 : false),
  })
  const others = !!runs.data?.some((r) => !r.mine)
  const columns = useMemo(() => backgroundRunColumns(others), [others])
  if (runs.error) return <QueryError error={runs.error} />
  if (!runs.data?.length) return null
  return (
    <section className="mt-8 grid gap-2">
      <h2 className="text-sm font-semibold">Recent</h2>
      <DataTable
        columns={columns}
        data={runs.data}
        flexColumn="file"
        embedded
        enableExport={false}
      />
    </section>
  )
}
