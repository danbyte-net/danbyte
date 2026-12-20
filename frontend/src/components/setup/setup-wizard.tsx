import { useEffect, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Check } from "lucide-react"

import type { Me, SetupStep } from "@/lib/api"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog"
import { Loading } from "@/components/loading"
import { QueryError } from "@/components/query-error"

import { STEP_META, progressOf, stepState } from "./steps"
import { SETUP_KEY, fetchSetup, useSetup } from "./use-setup"
import type { SetupController } from "./use-setup"
import { WelcomeStep } from "./step-welcome"
import { ConnectivityStep } from "./step-connectivity"
import { UseStep } from "./step-use"
import { SiteStep } from "./step-site"
import { AccessStep } from "./step-access"
import { LibraryStep } from "./step-library"
import { IntegrationsStep } from "./step-integrations"
import { DoneStep } from "./step-done"

const OPEN_EVENT = "danbyte:open-setup"

/** Open the setup wizard from anywhere (Settings → Tenant, the Guides card),
 * whatever the auto-open rules say. It shows the steps the user may edit,
 * filled with the current values. */
export function openSetupWizard() {
  window.dispatchEvent(new Event(OPEN_EVENT))
}

/** Whether the app shell should ask the server if the wizard opens: a
 * deployment admin on an install never set up, or a tenant not yet
 * dismissed. Everyone else never makes the request. */
export function shouldAskSetup(me: Me): boolean {
  if (!me.is_authenticated) return false
  return (
    (!!me.can_manage_deployment && me.setup_completed === false) ||
    me.onboarding_dismissed === false
  )
}

/**
 * First-time setup (docs/features/onboarding.md). Mounted once in the app
 * shell: opens by itself when the server says so (`auto_open`), or on
 * {@link openSetupWizard}. Every close - Finish, Skip setup, Escape - marks
 * it complete, so it never opens by itself again; each step has already
 * saved on Continue, so closing midway loses nothing.
 */
export function SetupWizard({ me }: { me: Me }) {
  const ask = shouldAskSetup(me)
  const probe = useQuery({
    queryKey: SETUP_KEY,
    queryFn: fetchSetup,
    enabled: ask,
    staleTime: Infinity,
  })
  // Latches: creating the first site mid-wizard must not close it.
  const [open, setOpen] = useState(false)
  const autoOpen = ask && !!probe.data?.auto_open
  useEffect(() => {
    if (autoOpen) setOpen(true)
  }, [autoOpen])
  useEffect(() => {
    const h = () => setOpen(true)
    window.addEventListener(OPEN_EVENT, h)
    return () => window.removeEventListener(OPEN_EVENT, h)
  }, [])
  return <WizardDialog open={open} onClose={() => setOpen(false)} />
}

function WizardDialog({
  open,
  onClose,
}: {
  open: boolean
  onClose: () => void
}) {
  const c = useSetup(open)
  const close = () => {
    void c.complete()
    onClose()
  }
  const meta = STEP_META[c.step]
  const last = c.step === "done"

  return (
    <Dialog open={open} onOpenChange={(o) => !o && close()}>
      <DialogContent
        size="4xl"
        onInteractOutside={(e) => e.preventDefault()}
        className="h-[min(40rem,calc(100dvh-2rem))] w-[min(56rem,calc(100vw-2rem))] gap-0 overflow-hidden p-0"
      >
        <div className="grid h-full min-h-0 md:grid-cols-[14rem_minmax(0,1fr)]">
          <Rail c={c} />
          <div className="flex min-h-0 min-w-0 flex-col">
            <NarrowProgress c={c} />
            <header className="space-y-1 px-6 pt-6 pr-12">
              <DialogTitle className="text-base font-semibold">
                {meta.title}
              </DialogTitle>
              <DialogDescription className="text-sm">
                {meta.line}
              </DialogDescription>
            </header>
            <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
              {c.state.isError ? (
                <QueryError error={c.state.error} />
              ) : c.state.isLoading ? (
                <Loading />
              ) : (
                <StepBody c={c} />
              )}
            </div>
            <footer className="flex items-center gap-2 border-t border-border px-6 py-3">
              {!last && (
                <Button variant="ghost" size="sm" onClick={close}>
                  Skip setup
                </Button>
              )}
              <div className="ml-auto flex items-center gap-2">
                {c.index > 0 && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={c.saving}
                    onClick={c.back}
                  >
                    Back
                  </Button>
                )}
                {c.step !== "welcome" && !last && (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={c.saving}
                    onClick={c.skip}
                  >
                    Skip
                  </Button>
                )}
                {last ? (
                  <Button size="sm" onClick={close}>
                    Finish
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    disabled={c.saving || c.state.isLoading || c.blocked}
                    onClick={() => void c.next()}
                  >
                    {c.saving ? "Saving…" : "Continue"}
                  </Button>
                )}
              </div>
            </footer>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function StepBody({ c }: { c: SetupController }) {
  const bodies: Record<SetupStep, React.ReactNode> = {
    welcome: <WelcomeStep />,
    connectivity: <ConnectivityStep c={c} />,
    use: <UseStep c={c} />,
    site: <SiteStep c={c} />,
    access: <AccessStep c={c} />,
    library: <LibraryStep c={c} />,
    integrations: <IntegrationsStep c={c} />,
    done: <DoneStep c={c} />,
  }
  return <>{bodies[c.step]}</>
}

function Rail({ c }: { c: SetupController }) {
  const p = progressOf(c.steps, c.index)
  return (
    <aside className="hidden min-h-0 flex-col border-r border-border bg-muted/40 p-5 md:flex">
      <img
        src="/branding/logo-full.png"
        alt="Danbyte"
        className="h-6 self-start object-contain dark:hidden"
      />
      <img
        src="/branding/logo-full-white.png"
        alt="Danbyte"
        className="hidden h-6 self-start object-contain dark:block"
      />
      <ol className="mt-8 space-y-1" aria-label="Setup steps">
        {c.steps.map((s, i) => {
          const state = stepState(i, c.index)
          const Icon = STEP_META[s].icon
          return (
            <li key={s}>
              <button
                type="button"
                // Going back is free; going ahead goes through Continue,
                // which saves.
                disabled={state === "upcoming" || c.saving}
                onClick={() => c.go(i)}
                aria-current={state === "current" ? "step" : undefined}
                className={cn(
                  "flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-sm whitespace-nowrap transition-colors outline-none",
                  "focus-visible:ring-2 focus-visible:ring-ring",
                  state === "current" &&
                    "bg-background font-medium text-foreground ring-1 ring-border",
                  state === "done" && "text-foreground hover:bg-background/60",
                  state === "upcoming" && "text-muted-foreground"
                )}
              >
                <span
                  className={cn(
                    "flex size-5 shrink-0 items-center justify-center rounded-md border",
                    state === "done" &&
                      "border-primary bg-primary text-primary-foreground",
                    state === "current" && "border-primary text-primary",
                    state === "upcoming" && "border-border"
                  )}
                >
                  {state === "done" ? (
                    <Check className="size-3" />
                  ) : (
                    <Icon className="size-3" />
                  )}
                </span>
                {STEP_META[s].label}
              </button>
            </li>
          )
        })}
      </ol>
      <div className="mt-auto space-y-1.5">
        <p className="text-[11px] text-muted-foreground tabular-nums">
          {p.at} of {p.total}
        </p>
        <div className="h-0.5 overflow-hidden rounded-md bg-border">
          <div
            className="h-full bg-primary transition-[width]"
            style={{ width: `${p.pct}%` }}
          />
        </div>
      </div>
    </aside>
  )
}

/** Narrow screens: the rail folds into one row above the title. */
function NarrowProgress({ c }: { c: SetupController }) {
  const p = progressOf(c.steps, c.index)
  return (
    <div className="space-y-1.5 border-b border-border px-6 py-3 md:hidden">
      <p className="text-xs text-muted-foreground tabular-nums">
        {STEP_META[c.step].label} · {p.at} of {p.total}
      </p>
      <div className="h-0.5 overflow-hidden rounded-md bg-border">
        <div className="h-full bg-primary" style={{ width: `${p.pct}%` }} />
      </div>
    </div>
  )
}
