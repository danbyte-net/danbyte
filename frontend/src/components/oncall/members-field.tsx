import {
  DndContext,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from "@dnd-kit/core"
import {
  SortableContext,
  arrayMove,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import type { ReactNode } from "react"
import { ArrowDown, ArrowUp, GripVertical, X } from "lucide-react"

import { Field } from "@/components/forms"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Combobox } from "@/components/ui/combobox"
import { InfoTip } from "@/components/ui/info-tip"
import { cn } from "@/lib/utils"
import type { useOnCallPeople } from "./use-oncall"

/** The people of a rotation, in their order: drag, or the arrows. Each may
 * have a standby, who stays with them when the order changes. */
export function MembersField({
  value,
  onChange,
  standbys,
  onStandby,
  people,
  error,
}: {
  value: string[]
  onChange: (next: string[]) => void
  /** By person of `value`. */
  standbys: Record<string, string | null>
  onStandby: (person: string, standby: string | null) => void
  people: ReturnType<typeof useOnCallPeople>
  error?: string
}) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } })
  )
  const move = (from: number, to: number) =>
    onChange(arrayMove(value, from, to))
  return (
    <Field label="People" error={error} group>
      <div className="grid gap-2">
        {value.length > 0 && (
          <DndContext
            sensors={sensors}
            collisionDetection={closestCenter}
            onDragEnd={({ active, over }) => {
              if (over && active.id !== over.id)
                move(
                  value.indexOf(String(active.id)),
                  value.indexOf(String(over.id))
                )
            }}
          >
            <SortableContext
              items={value}
              strategy={verticalListSortingStrategy}
            >
              <div className="flex justify-between gap-2 px-2 text-xs text-muted-foreground">
                <span>On call</span>
                <span className="flex w-1/2 items-center gap-1 pl-1">
                  Standby
                  <InfoTip>
                    Gets the alert when the person on call doesn't acknowledge.
                  </InfoTip>
                </span>
              </div>
              <ol className="divide-y divide-border rounded-md border border-border">
                {value.map((id, i) => {
                  const o = people.optionOf(id)
                  return (
                    <MemberRow
                      key={id}
                      id={id}
                      place={i + 1}
                      name={o?.label ?? "…"}
                      leading={o?.leading}
                      note={o?.note}
                      standby={
                        <Combobox
                          aria-label={`Standby for ${o?.label ?? "…"}`}
                          className="h-7"
                          value={standbys[id] ?? null}
                          onChange={(v) => onStandby(id, v)}
                          options={people.options.filter(
                            (p) => !people.same(id, p.value)
                          )}
                          tabs={people.tabs}
                          noneLabel="Nobody"
                          placeholder="Nobody"
                        />
                      }
                      onUp={i > 0 ? () => move(i, i - 1) : undefined}
                      onDown={
                        i < value.length - 1 ? () => move(i, i + 1) : undefined
                      }
                      onRemove={() => onChange(value.filter((v) => v !== id))}
                    />
                  )
                })}
              </ol>
            </SortableContext>
          </DndContext>
        )}
        <Combobox
          aria-label="Add a person"
          value={null}
          onChange={(v) => v && onChange([...value, v])}
          options={people.options.filter(
            (o) => !value.some((v) => people.same(v, o.value))
          )}
          tabs={people.tabs}
          placeholder="Add a person…"
        />
      </div>
    </Field>
  )
}

function MemberRow({
  id,
  place,
  name,
  leading,
  note,
  standby,
  onUp,
  onDown,
  onRemove,
}: {
  id: string
  place: number
  name: string
  /** The avatar. */
  leading?: ReactNode
  /** Why this person can't be reached. */
  note?: string
  standby: ReactNode
  onUp?: () => void
  onDown?: () => void
  onRemove: () => void
}) {
  const s = useSortable({ id })
  return (
    <li
      ref={s.setNodeRef}
      style={{
        transform: CSS.Translate.toString(s.transform),
        transition: s.transition,
      }}
      className={cn(
        "flex h-10 items-center gap-2 bg-background px-2 text-[13px] first:rounded-t-md last:rounded-b-md",
        s.isDragging && "relative z-10 opacity-80"
      )}
    >
      <button
        type="button"
        {...s.attributes}
        {...s.listeners}
        tabIndex={-1}
        aria-label={`Drag ${name}`}
        className="cursor-grab touch-none text-muted-foreground"
      >
        <GripVertical className="h-3.5 w-3.5" />
      </button>
      <span className="num w-4 text-right text-muted-foreground">{place}</span>
      {leading}
      <span className="min-w-0 truncate">{name}</span>
      {note && <Badge variant="destructive">{note}</Badge>}
      <span className="ml-auto flex w-1/2 shrink-0 items-center gap-1">
        <span className="min-w-0 flex-1">{standby}</span>
        <Button
          type="button"
          size="icon-xs"
          variant="ghost"
          aria-label={`Move ${name} up`}
          disabled={!onUp}
          onClick={onUp}
        >
          <ArrowUp />
        </Button>
        <Button
          type="button"
          size="icon-xs"
          variant="ghost"
          aria-label={`Move ${name} down`}
          disabled={!onDown}
          onClick={onDown}
        >
          <ArrowDown />
        </Button>
        <Button
          type="button"
          size="icon-xs"
          variant="ghost"
          aria-label={`Remove ${name}`}
          onClick={onRemove}
        >
          <X />
        </Button>
      </span>
    </li>
  )
}
