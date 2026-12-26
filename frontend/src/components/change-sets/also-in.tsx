import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"

import { api } from "@/lib/api"
import type { ChangeSet, ChangeSetCompare } from "@/lib/api"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { SimpleTable } from "@/components/ui/simple-table"
import type { SimpleColumn } from "@/components/ui/simple-table"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"

type Both = ChangeSetCompare["objects"][number]

/** Another open set changes the same objects: whichever goes live second
 * meets the other's values. Said here, before that. */
export function AlsoIn({
  set,
  others,
}: {
  set: ChangeSet
  others: { id: string; name: string; objects: number }[]
}) {
  const [other, setOther] = useState<string | null>(null)
  return (
    <>
      {others.map((o) => (
        <span key={o.id} className="flex items-center gap-1 text-[13px]">
          <Badge variant="warning">
            {o.objects === 1 ? "1 object" : `${o.objects} objects`}
          </Badge>
          also changed in
          <Button
            variant="link"
            size="sm"
            className="h-auto px-0"
            onClick={() => setOther(o.id)}
          >
            {o.name}
          </Button>
        </span>
      ))}
      {other && (
        <CompareDialog set={set} other={other} onClose={() => setOther(null)} />
      )}
    </>
  )
}

const columns: SimpleColumn<Both>[] = [
  { id: "name", header: "Object", cell: (r) => r.name, flex: true },
  {
    id: "both",
    header: "Both change",
    cell: (r) =>
      r.here === "delete" || r.there === "delete" ? (
        <Badge variant="destructive">
          {r.here === r.there
            ? "Deleted in both"
            : r.here === "delete"
              ? "Deleted here"
              : "Deleted there"}
        </Badge>
      ) : r.fields.length ? (
        r.fields.map((f) => f.label).join(", ")
      ) : (
        <span className="text-muted-foreground">Different fields</span>
      ),
  },
]

function CompareDialog({
  set,
  other,
  onClose,
}: {
  set: ChangeSet
  other: string
  onClose: () => void
}) {
  const q = useQuery({
    queryKey: ["change-set", set.id, "compare", other],
    queryFn: () =>
      api<ChangeSetCompare>(
        `/api/change-sets/${set.id}/compare/?with=${other}`
      ),
  })
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="lg">
        <DialogHeader>
          <DialogTitle>
            {q.data ? (
              <>
                In {set.name} and{" "}
                <Link
                  to="/change-sets/$id"
                  params={{ id: other }}
                  className="hover:underline"
                  onClick={onClose}
                >
                  {q.data.with.name}
                </Link>
              </>
            ) : (
              "In both"
            )}
          </DialogTitle>
        </DialogHeader>
        {q.error ? (
          <QueryError error={q.error} />
        ) : !q.data ? (
          <Loading />
        ) : (
          <SimpleTable
            columns={columns}
            data={q.data.objects}
            getRowKey={(r) => r.object_id}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
