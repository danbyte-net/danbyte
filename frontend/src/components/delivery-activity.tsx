import { Link } from "@tanstack/react-router"
import { useQuery, useQueryClient } from "@tanstack/react-query"

import { api } from "@/lib/api"
import type { DeliveryActivity } from "@/lib/api"
import { useDateFormat } from "@/lib/datetime"
import { ActivityList, PartTitle, WriteBox } from "@/components/activity-list"
import type { ActivityVariant } from "@/components/activity-list"
import { OutsideSet } from "@/components/change-sets/outside-set"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

// What happened to a delivery, latest first
// (docs/features/deliveries.md#activity).

const VARIANT: Record<DeliveryActivity["kind"], ActivityVariant> = {
  made: "outline",
  sent: "secondary",
  changed: "secondary",
  confirmed: "success",
  removed: "outline",
  declined: "destructive",
  cancelled: "outline",
  closed: "outline",
  late: "destructive",
  told: "outline",
  note: "outline",
}

function variantOf(a: DeliveryActivity): ActivityVariant {
  const bad = /\b(missing|damaged)\b/
  if (a.kind === "confirmed" && bad.test(a.text)) return "warning"
  return a.failed ? "warning" : VARIANT[a.kind]
}

/** The devices and parts behind one line, when it does not name them all. */
function Rows({ a }: { a: DeliveryActivity }) {
  return (
    <ul className="grid gap-1.5 text-[13px]">
      {a.rows.map((r, i) => (
        <li key={i} className="flex flex-wrap items-center gap-x-3">
          {r.object_id && r.kind === "device" ? (
            <Link
              to="/devices/$id"
              params={{ id: r.object_id }}
              className="link font-medium"
            >
              {r.name}
            </Link>
          ) : (
            <span className="font-medium">{r.name}</span>
          )}
          <span className="text-muted-foreground">
            {[r.state === "added" ? "added" : r.outcome, r.note]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </li>
      ))}
      {a.hidden > 0 && (
        <li className="text-muted-foreground">
          {a.hidden} more you may not view
        </li>
      )}
    </ul>
  )
}

export function DeliveryActivityList({ id }: { id: string }) {
  const { formatDate } = useDateFormat()
  const qc = useQueryClient()
  const key = ["delivery-activity", id]
  const refresh = () => qc.invalidateQueries({ queryKey: key })
  const q = useQuery({
    queryKey: key,
    queryFn: () =>
      api<{ results: DeliveryActivity[] }>(`/api/deliveries/${id}/activity/`),
    // Who was told is known only after the mails went out.
    refetchInterval: 30_000,
  })
  const journal = (path: string, method: string, body?: unknown) =>
    api(`/api/journal/${path}`, {
      method,
      body: body ? JSON.stringify(body) : undefined,
    }).then(refresh)

  return (
    <section className="grid gap-2">
      <PartTitle>Activity</PartTitle>
      <div>
        <OutsideSet what="Notes" className="block">
          {(blocked) => (
            <WriteBox
              label="Note"
              placeholder="Write a note"
              button="Add note"
              writes="POST /api/journal/"
              disabled={blocked}
              onSend={(comments) =>
                journal("", "POST", {
                  object_type: "deliveries.delivery",
                  object_id: id,
                  kind: "info",
                  comments,
                })
              }
            />
          )}
        </OutsideSet>
        {q.isError ? (
          <QueryError error={q.error} />
        ) : q.isLoading ? (
          <Loading />
        ) : (
          <ActivityList
            lines={q.data?.results ?? []}
            variantOf={variantOf}
            word="note"
            before={(a) =>
              a.due && <span>Expected on {formatDate(a.due)}</span>
            }
            value={(field, v) => (field === "expected_on" ? formatDate(v) : v)}
            rows={(a) =>
              (a.rows.length > 1 || (a.rows.length > 0 && a.hidden > 0)) && (
                <Rows a={a} />
              )
            }
            writes={{
              edit: "PATCH /api/journal/{}/",
              delete: "DELETE /api/journal/{}/",
            }}
            onEdit={(a, comments) =>
              journal(`${a.note?.id}/`, "PATCH", { comments })
            }
            onDelete={(a) => journal(`${a.note?.id}/`, "DELETE")}
          />
        )}
      </div>
    </section>
  )
}
