import { useEffect, useId, useLayoutEffect, useRef, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Plus, Sparkles } from "lucide-react"

import { api } from "@/lib/api"
import type { ChatStatus } from "@/lib/api"
import { changedBy, useFormFill } from "@/lib/use-form-fill"
import type { Filled, FormDraft, NewTag } from "@/lib/use-form-fill"
import { useCreateTag } from "@/lib/use-create-tag"
import { cn } from "@/lib/utils"
import { TitleAside } from "@/components/edit-page-shell"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"

/** How long a changed field stays marked. */
const MARKED_MS = 2500

/** The assistant on a form, at the right of the page's title: an icon that opens into
 * a text field. It writes into the form and never saves. Nothing at all where it is
 * off, or for who may not save the form. */
export function FormAssistant({
  form,
  id,
  allowed,
  placeholder,
  values,
  labels,
  fill,
  addTag,
  onMark,
}: {
  form: string
  id?: string
  /** The person may save this form. */
  allowed: boolean
  placeholder: string
  /** The form as it would be saved now. */
  values: Record<string, unknown>
  /** How its fields are called, for "Changed: …". */
  labels: Record<string, string>
  /** Puts what changed in the form; gives back what undoes it. */
  fill: (changes: FormDraft["body"], refs: FormDraft["refs"]) => () => void
  /** Puts a tag that was just made in its places in the form, undone as the above. */
  addTag: (places: NewTag[], id: number) => () => void
  /** The fields to mark for a moment. */
  onMark: (keys: string[]) => void
}) {
  const status = useQuery({
    queryKey: ["chat-status"],
    queryFn: () => api<ChatStatus>("/api/assistant/status/"),
    staleTime: 5 * 60_000,
    retry: false,
  })
  if (!allowed || !status.data?.forms?.includes(form)) return null
  return (
    <TitleAside>
      <Asking
        {...{ form, id, placeholder, values, labels, fill, addTag, onMark }}
      />
    </TitleAside>
  )
}

function Asking({
  form,
  id,
  placeholder,
  values,
  labels,
  fill,
  addTag,
  onMark,
}: Omit<Parameters<typeof FormAssistant>[0], "allowed">) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState("")
  const [asked, setAsked] = useState("")
  const [answer, setAnswer] = useState<Filled | null>(null)
  const [undo, setUndo] = useState<{
    run: () => void
    keys: string[]
  } | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const icon = useRef<HTMLButtonElement>(null)
  const panel = useId()
  // Focus goes in the field when somebody opens it, not when an answer does.
  const pressed = useRef(false)
  useLayoutEffect(() => {
    if (open && pressed.current) input.current?.focus()
    pressed.current = false
  }, [open])

  const mark = useRef(onMark)
  useEffect(() => {
    mark.current = onMark
  })
  useEffect(() => {
    if (!undo) return
    mark.current(undo.keys)
    const t = window.setTimeout(() => mark.current([]), MARKED_MS)
    return () => {
      window.clearTimeout(t)
      mark.current([])
    }
  }, [undo])

  const { step, error, ask, stop } = useFormFill({
    form,
    id,
    onFilled: (got, sent) => {
      setAnswer(got)
      setText("")
      setOpen(true)
      const changes = changedBy(got.body ?? {}, sent)
      const keys = Object.keys(changes).filter((k) => k in labels)
      setUndo(keys.length ? { run: fill(changes, got.refs), keys } : null)
    },
  })
  const working = step !== null

  const send = (what: string) => {
    const words = what.trim()
    if (!words || working) return
    setAsked(words)
    setAnswer(null)
    setUndo(null)
    ask(words, values)
    input.current?.focus()
  }
  const close = () => {
    setOpen(false)
    icon.current?.focus()
  }

  return (
    <div
      ref={box}
      data-testid="form-assistant"
      className={cn(
        "transition-[width] duration-200 ease-out motion-reduce:transition-none",
        open ? "w-[min(30rem,55cqw)]" : "w-8"
      )}
      onKeyDown={(e) => {
        if (e.key !== "Escape" || !open) return
        e.stopPropagation()
        close()
      }}
      onBlur={(e) => {
        // Nothing typed, nothing asked: it goes back to the icon by itself.
        if (box.current?.contains(e.relatedTarget)) return
        if (open && !text.trim() && !asked) setOpen(false)
      }}
    >
      <div
        className={cn(
          "flex h-8 items-center gap-1 rounded-md",
          open &&
            "bg-card ring-1 ring-input transition-shadow ring-inset focus-within:ring-ring motion-reduce:transition-none"
        )}
      >
        <Tooltip>
          <TooltipTrigger asChild>
            <Button
              ref={icon}
              type="button"
              variant="ghost"
              size="icon-sm"
              className="shrink-0 text-muted-foreground hover:text-foreground"
              aria-label={open ? "Close the assistant" : "Ask the assistant"}
              aria-expanded={open}
              aria-controls={panel}
              onClick={() => {
                if (open) return close()
                pressed.current = true
                setOpen(true)
              }}
            >
              <Sparkles className="h-4 w-4" />
            </Button>
          </TooltipTrigger>
          <TooltipContent side="bottom">
            {open ? "Close" : "Ask the assistant"}
          </TooltipContent>
        </Tooltip>
        {open && (
          <>
            <input
              ref={input}
              value={text}
              maxLength={2000}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" || e.nativeEvent.isComposing) return
                e.preventDefault()
                send(text)
              }}
              placeholder={asked ? "Change something else…" : placeholder}
              aria-label="What the rule should do"
              autoComplete="off"
              className="h-full min-w-0 flex-1 bg-transparent text-[13px] outline-none placeholder:text-muted-foreground"
            />
            {working ? (
              <Button
                type="button"
                variant="outline"
                size="xs"
                className="mr-1"
                onClick={() => {
                  stop()
                  setAsked("")
                  setText((t) => t || asked)
                }}
              >
                Stop
              </Button>
            ) : (
              <Button
                type="button"
                size="xs"
                className="mr-1"
                disabled={!text.trim()}
                onClick={() => send(text)}
              >
                Ask
              </Button>
            )}
          </>
        )}
      </div>

      {/* Always there, so a screen reader hears what is put in it. */}
      <div id={panel} aria-live="polite" hidden={!open}>
        {(working || error || answer) && asked && (
          // The room of an answer from the start, so the form moves once.
          <div className="flex min-h-20 flex-col justify-between gap-2 px-2.5 pt-2 text-[13px]">
            {working ? (
              <p className="animate-pulse text-muted-foreground motion-reduce:animate-none">
                {step}…
              </p>
            ) : error ? (
              <>
                <p>{error}</p>
                <div>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={() => send(asked)}
                  >
                    Try again
                  </Button>
                </div>
              </>
            ) : (
              answer && (
                <>
                  <p>{answer.text}</p>
                  {answer.choices.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {answer.choices.map((c) => (
                        <Button
                          key={c}
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={() => send(c)}
                        >
                          {c}
                        </Button>
                      ))}
                    </div>
                  )}
                  <NewTags
                    tags={answer.new_tags ?? []}
                    may={!!answer.may_add_tags}
                    onMade={(places, tag) => {
                      const back = addTag(places, tag)
                      const key = places[0].field
                      // The keys of a step are shown as one.
                      const at = key in labels ? key : "steps"
                      setUndo((was) => ({
                        // The newest first, so all of it goes.
                        run: () => {
                          back()
                          was?.run()
                        },
                        keys: [...new Set([...(was?.keys ?? []), at])],
                      }))
                      setAnswer(
                        (was) =>
                          was && {
                            ...was,
                            new_tags: was.new_tags?.filter(
                              (t) => t.name !== places[0].name
                            ),
                          }
                      )
                    }}
                  />
                  {undo && (
                    <div className="flex items-center gap-2 text-[12px] text-muted-foreground">
                      <span className="min-w-0 flex-1">
                        Changed:{" "}
                        {undo.keys.map((k, i) => (
                          <span key={k}>
                            {i > 0 && ", "}
                            <button
                              type="button"
                              className="link"
                              onClick={() => {
                                show(k)
                                onMark([k])
                                window.setTimeout(() => onMark([]), MARKED_MS)
                              }}
                            >
                              {labels[k].toLowerCase()}
                            </button>
                          </span>
                        ))}
                      </span>
                      <Button
                        type="button"
                        variant="outline"
                        size="xs"
                        onClick={() => {
                          undo.run()
                          setUndo(null)
                        }}
                      >
                        Undo
                      </Button>
                    </div>
                  )}
                </>
              )
            )}
          </div>
        )}
      </div>
    </div>
  )
}

/** The tags a rule should set and that aren't there yet: a button makes one, as the person,
 * and puts it in the form. */
function NewTags({
  tags,
  may,
  onMade,
}: {
  tags: NewTag[]
  may: boolean
  onMade: (places: NewTag[], id: number) => void
}) {
  const names = [...new Set(tags.map((t) => t.name))]
  const create = useCreateTag((tag, name) =>
    onMade(
      tags.filter((t) => t.name === name),
      tag.id
    )
  )
  const [all, setAll] = useState(false)
  const createAll = async () => {
    setAll(true)
    // One that can't be made has said why, and keeps its button.
    for (const n of names) await create.mutateAsync(n).catch(() => null)
    setAll(false)
  }
  if (!names.length) return null
  const busy = all || create.isPending
  const quoted = names.map((n) => `"${n}"`).join(" and ")
  if (!may)
    return (
      <p>
        {names.length === 1
          ? `The tag ${quoted} doesn't exist, and you can't add tags.`
          : `The tags ${quoted} don't exist, and you can't add tags.`}
      </p>
    )
  return (
    <div className="flex flex-wrap gap-1.5">
      {names.map((n) => (
        <Button
          key={n}
          writes="POST /api/tags/"
          type="button"
          size="xs"
          variant={names.length > 1 ? "outline" : "default"}
          disabled={busy}
          onClick={() => create.mutate(n)}
        >
          <Plus /> Create tag "{n}"
        </Button>
      ))}
      {names.length > 1 && (
        <Button
          writes="POST /api/tags/"
          type="button"
          size="xs"
          disabled={busy}
          onClick={() => void createAll()}
        >
          <Plus /> Create all
        </Button>
      )}
    </div>
  )
}

/** A field the assistant can write: ringed for a moment when it did, and found from
 * "Changed: …". */
export function Marked({
  fields,
  marked,
  className,
  children,
}: {
  /** Its key in the form, or several with a space. */
  fields: string
  marked: string[]
  className?: string
  children: React.ReactNode
}) {
  return (
    <div
      data-field={fields}
      data-filled={
        fields.split(" ").some((f) => marked.includes(f)) || undefined
      }
      className={className}
    >
      {children}
    </div>
  )
}

/** Brings a changed field into view. */
function show(key: string) {
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches
  document
    .querySelector(`[data-field~="${key}"]`)
    ?.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" })
}
