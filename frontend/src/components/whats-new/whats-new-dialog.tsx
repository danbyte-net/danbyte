import { useEffect, useRef, useState } from "react"
import { Link } from "@tanstack/react-router"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ExternalLink } from "lucide-react"

import { api } from "@/lib/api"
import type { Me } from "@/lib/api"
import { apiErrorToast } from "@/lib/api-toast"
import { useDateFormat } from "@/lib/datetime"
import { docsUrl } from "@/lib/docs"
import {
  WHATS_NEW_KEY,
  anotherModalOpen,
  onOpenWhatsNew,
  releasesToShow,
  shouldAutoOpen,
} from "@/lib/whats-new"
import type {
  WhatsNewItem,
  WhatsNewRelease,
  WhatsNewState,
} from "@/lib/whats-new"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { FormCheckbox } from "@/components/forms"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"
import { useSetupWizardActive } from "./use-setup-active"

/** How long the shell settles before the dialog may open by itself. */
const SETTLE_MS = 1500

export function useWhatsNew(enabled = true) {
  return useQuery({
    queryKey: WHATS_NEW_KEY,
    queryFn: () => api<WhatsNewState>("/api/whats-new/"),
    enabled,
    staleTime: 10 * 60_000,
  })
}

export function useMarkWhatsNewSeen() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { muted?: boolean; advance?: boolean } = {}) =>
      api<WhatsNewState>("/api/whats-new/seen/", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: (data) => qc.setQueryData(WHATS_NEW_KEY, data),
    onError: (e: unknown) => apiErrorToast(e),
  })
}

/**
 * The release highlights after an update. Mounted once in the app shell,
 * after sign-in. Opens by itself once, when something is pending, the shell
 * has settled, no other dialog is open and setup is not running; the user
 * menu and `openWhatsNew()` open it at any time.
 */
export function WhatsNew({
  me,
  settleMs = SETTLE_MS,
}: {
  me: Me
  /** Tests open it without waiting. */
  settleMs?: number
}) {
  const state = useWhatsNew(me.is_authenticated)
  const setupActive = useSetupWizardActive(me)
  const mark = useMarkWhatsNewSeen()
  const [open, setOpen] = useState(false)
  const [muted, setMuted] = useState(false)
  // Once per page load: a close never brings it back before the next one.
  const autoDone = useRef(false)
  const [settled, setSettled] = useState(false)

  useEffect(() => {
    const t = window.setTimeout(() => setSettled(true), settleMs)
    return () => window.clearTimeout(t)
  }, [settleMs])

  useEffect(
    () =>
      onOpenWhatsNew(() => {
        // A tick later: a menu that fired it finishes closing (and hands
        // back focus) before the dialog takes it.
        window.setTimeout(() => {
          autoDone.current = true
          setMuted(state.data?.muted ?? false)
          setOpen(true)
        }, 0)
      }),
    [state.data?.muted]
  )

  useEffect(() => {
    if (!settled || open) return
    const data = state.data
    const go = (modalOpen: boolean) =>
      shouldAutoOpen(data, {
        setupActive,
        modalOpen,
        dismissed: autoDone.current,
      })
    if (!go(false)) return
    const show = () => {
      autoDone.current = true
      setMuted(data?.muted ?? false)
      setOpen(true)
    }
    if (!anotherModalOpen()) {
      show()
      return
    }
    // Another dialog is up: look again shortly rather than never.
    const t = window.setInterval(() => {
      if (!anotherModalOpen()) {
        window.clearInterval(t)
        show()
      }
    }, 2000)
    return () => window.clearInterval(t)
  }, [settled, open, state.data, setupActive])

  const close = () => {
    if (!open) return
    setOpen(false)
    autoDone.current = true
    const changed = muted !== (state.data?.muted ?? false)
    mark.mutate(changed ? { muted } : {})
  }

  if (!open) return null
  return (
    <Dialog open onOpenChange={(o) => !o && close()}>
      <DialogContent size="lg" showCloseButton={false}>
        {state.isPending || state.isError ? (
          <div className="w-[min(39rem,calc(100vw-5rem))]">
            <DialogTitle className="sr-only">What&rsquo;s new</DialogTitle>
            {state.isPending ? <Loading /> : <QueryError error={state.error} />}
          </div>
        ) : (
          <WhatsNewBody
            state={state.data}
            muted={muted}
            onMuted={setMuted}
            onClose={close}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

function WhatsNewBody({
  state,
  muted,
  onMuted,
  onClose,
}: {
  state: WhatsNewState
  muted: boolean
  onMuted: (v: boolean) => void
  onClose: () => void
}) {
  const { formatDate } = useDateFormat()
  const releases = releasesToShow(state)
  const one = releases.length === 1 ? releases[0] : null
  const notesUrl = releases[0]?.release_url ?? null
  const steps = state.pending_upgrade_notes ?? 0

  return (
    // The dialog sizes to its content; this holds the text to a readable
    // measure instead of letting long lines widen it.
    <div className="flex w-[min(39rem,calc(100vw-5rem))] flex-col gap-5">
      <DialogHeader>
        <DialogTitle className="text-base">What&rsquo;s new</DialogTitle>
        <DialogDescription className="text-xs tabular-nums">
          {one ? (
            <>
              Danbyte {one.version}
              {one.date && <> · {formatDate(one.date)}</>}
            </>
          ) : releases.length ? (
            `${releases.length} releases since you last looked`
          ) : (
            `Danbyte ${state.current}`
          )}
        </DialogDescription>
      </DialogHeader>

      <div className="-mx-1 max-h-[60dvh] space-y-6 overflow-y-auto px-1">
        {releases.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No highlights for this release.
          </p>
        )}
        {releases.map((r) => (
          <ReleaseSection
            key={r.version}
            release={r}
            heading={!one}
            date={r.date ? formatDate(r.date) : ""}
            onNavigate={onClose}
          />
        ))}
      </div>

      {steps > 0 && (
        <div className="flex items-center gap-2 rounded-md border border-border px-3 py-2 text-xs">
          <Badge variant="warning">{steps}</Badge>
          <span className="whitespace-nowrap">
            {steps === 1 ? "Upgrade step to do" : "Upgrade steps to do"}
          </span>
          <Link
            to="/settings/updates"
            className="link ml-auto whitespace-nowrap"
            onClick={onClose}
          >
            Settings → Updates
          </Link>
        </div>
      )}

      <DialogFooter className="items-center sm:justify-between">
        <FormCheckbox
          className="items-center whitespace-nowrap"
          label="Don't show after updates"
          checked={muted}
          onChange={onMuted}
        />
        <div className="flex items-center gap-2">
          {notesUrl && (
            <Button variant="ghost" size="sm" asChild>
              <a href={notesUrl} target="_blank" rel="noreferrer">
                Full release notes
                <ExternalLink className="size-3.5 opacity-60" />
              </a>
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={onClose}>
            Close
          </Button>
        </div>
      </DialogFooter>
    </div>
  )
}

function ReleaseSection({
  release,
  heading,
  date,
  onNavigate,
}: {
  release: WhatsNewRelease
  heading: boolean
  date: string
  onNavigate: () => void
}) {
  return (
    <section className="space-y-2">
      {heading && (
        <h3 className="flex items-baseline gap-2 border-b border-border pb-1.5 text-sm">
          <span className="font-mono font-medium">{release.version}</span>
          {release.title && (
            <span className="truncate text-muted-foreground">
              {release.title}
            </span>
          )}
          {date && (
            <span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">
              {date}
            </span>
          )}
        </h3>
      )}
      <ul className="list-disc space-y-2 pl-5 text-sm marker:text-muted-foreground">
        {release.items.map((item) => (
          <ChangeLine key={item.title} item={item} onNavigate={onNavigate} />
        ))}
      </ul>
    </section>
  )
}

/** One change: its name (a link to the page when it has one), a line about
 * it, and its docs page. */
function ChangeLine({
  item,
  onNavigate,
}: {
  item: WhatsNewItem
  onNavigate: () => void
}) {
  return (
    <li>
      {item.to ? (
        <Link
          to={item.to as never}
          className="link font-medium"
          onClick={onNavigate}
        >
          {item.title}
        </Link>
      ) : (
        <span className="font-medium">{item.title}</span>
      )}
      <span className="text-muted-foreground">: {item.body}</span>
      {item.docs && (
        <>
          {" "}
          <a
            href={docsUrl(item.docs)}
            target="_blank"
            rel="noreferrer"
            className="link text-xs whitespace-nowrap text-muted-foreground"
          >
            Docs
          </a>
        </>
      )}
    </li>
  )
}
