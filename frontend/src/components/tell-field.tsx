import { useQuery } from "@tanstack/react-query"
import { Users, X } from "lucide-react"

import { api } from "@/lib/api"
import type { UserAvatarInfo } from "@/lib/api"
import { Field } from "@/components/forms"
import { Badge } from "@/components/ui/badge"
import { MultiCombobox } from "@/components/ui/multi-combobox"
import { UserAvatar } from "@/components/user-avatar"

export interface TellPick {
  kind: "u" | "g"
  id: number
  value: string
  label: string
  avatar?: UserAvatarInfo | null
}

interface Recipients {
  people: { id: number; name: string; avatar?: UserAvatarInfo }[]
  groups: { id: number; name: string }[]
}

const TELL_TABS = [
  { value: "u", label: "People" },
  { value: "g", label: "Groups" },
]

/** The person's avatar or a group's icon, in the same slot so rows line up. */
function TellIcon({ pick }: { pick: TellPick }) {
  return pick.kind === "u" ? (
    <UserAvatar name={pick.label} avatar={pick.avatar} id={pick.id} size="sm" />
  ) : (
    <span className="flex size-5 items-center justify-center text-muted-foreground">
      <Users className="size-3.5" />
    </span>
  )
}

/** People and groups to tell besides those who are told anyway. `url` lists
 * whom one may pick. */
export function TellField({
  url,
  emptyText,
  info,
  value,
  onChange,
  error,
}: {
  url: string
  emptyText: string
  info?: string
  value: TellPick[]
  onChange: (v: TellPick[]) => void
  error?: string
}) {
  const q = useQuery({
    queryKey: ["tell-recipients", url],
    queryFn: () => api<Recipients>(url),
    retry: false,
  })
  const picks: TellPick[] = [
    ...(q.data?.people ?? []).map((p) => ({
      kind: "u" as const,
      id: p.id,
      value: `u:${p.id}`,
      label: p.name,
      avatar: p.avatar,
    })),
    ...(q.data?.groups ?? []).map((g) => ({
      kind: "g" as const,
      id: g.id,
      value: `g:${g.id}`,
      label: g.name,
    })),
  ]
  const taken = new Set(value.map((v) => v.value))
  return (
    <Field label="Also tell" info={info} error={error}>
      <div className="grid gap-2">
        <MultiCombobox
          options={picks
            .filter((p) => !taken.has(p.value))
            .map((p) => ({
              value: p.value,
              label: p.label,
              tab: p.kind,
              icon: <TellIcon pick={p} />,
            }))}
          tabs={TELL_TABS}
          onAdd={(picked) => {
            const byValue = new Map(picks.map((p) => [p.value, p]))
            onChange([
              ...value,
              ...picked.flatMap((p) => byValue.get(p.value) ?? []),
            ])
          }}
          placeholder="People or groups"
          searchPlaceholder="Search…"
          emptyText={emptyText}
          loading={q.isLoading}
        />
        {value.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {value.map((v) => (
              <Badge key={v.value} variant="secondary" className="gap-1 pl-1">
                {v.kind === "u" ? (
                  <UserAvatar
                    name={v.label}
                    avatar={v.avatar}
                    id={v.id}
                    size="xs"
                  />
                ) : (
                  <Users className="size-3 text-muted-foreground" />
                )}
                {v.label}
                <button
                  type="button"
                  aria-label={`Don't tell ${v.label}`}
                  onClick={() =>
                    onChange(value.filter((x) => x.value !== v.value))
                  }
                >
                  <X className="h-3 w-3" />
                </button>
              </Badge>
            ))}
          </div>
        )}
      </div>
    </Field>
  )
}
