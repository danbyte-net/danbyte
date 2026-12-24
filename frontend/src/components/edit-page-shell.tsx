import { usePageTitle } from "@/lib/page-title"
import { createContext, useContext, useEffect, useState } from "react"
import { createPortal } from "react-dom"
import { Link, useRouterState } from "@tanstack/react-router"
import { ChevronLeft, ChevronRight } from "lucide-react"

import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { holdObject, releaseObject } from "@/lib/edit-hold"
import { pageObject } from "@/lib/object-routes"
import { useRegisterPresence } from "@/lib/presence-context"
import { EditingNotice } from "@/components/editing-notice"
import { PlanModeBanner } from "@/components/planning/plan-mode-banner"

// Shared shell for every /new and /$id/edit page. Owns the breadcrumb
// header, the centered max-width container, and the title block so each
// route file only needs to render `<EditPageShell>` + the form body.

export interface BreadcrumbCrumb {
  label: React.ReactNode
  to?: string
  params?: Record<string, string>
}

export interface EditPageShellProps {
  /** Wide (multi-column) form layout - max-w-6xl instead of 2xl. */
  wide?: boolean
  /** Crumbs left → right. Last one is rendered as plain text (the current page). */
  crumbs: BreadcrumbCrumb[]
  /** Big heading. */
  title: React.ReactNode
  /** Optional one-line subtitle under the heading. */
  subtitle?: React.ReactNode
  className?: string
  children: React.ReactNode
}

const AsideContext = createContext<HTMLElement | null>(null)

/** Puts something of the form at the right of the page's title. */
export function TitleAside({ children }: { children: React.ReactNode }) {
  const aside = useContext(AsideContext)
  return aside && createPortal(children, aside)
}

// Every `…/$id/edit` route announces this person as *editing* the object the
// route names, so nobody has to remember to pass it.
function useEditing(): string | null {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const page = pageObject(pathname)
  const id = page?.editing ? page.id : undefined
  useRegisterPresence(page?.objectType ?? "", id, "editing")
  useEffect(() => {
    if (!id) return
    return () => releaseObject(id)
  }, [id])
  return id ?? null
}

export function EditPageShell({
  wide,
  crumbs,
  title,
  subtitle,
  className,
  children,
}: EditPageShellProps) {
  usePageTitle(typeof title === "string" ? title : null)
  const editing = useEditing()
  const [aside, setAside] = useState<HTMLElement | null>(null)
  // From the first key or click on, the form is theirs to finish.
  const hold = () => {
    if (editing) holdObject(editing)
  }
  const last = crumbs[crumbs.length - 1]
  const lead = crumbs.slice(0, -1)
  return (
    <div className="flex h-full flex-1 flex-col">
      <header className="flex h-14 shrink-0 [scrollbar-width:none] items-center gap-1.5 overflow-x-auto border-b border-border px-4 lg:px-6 [&::-webkit-scrollbar]:hidden [&>*]:shrink-0">
        {lead.map((c, i) => (
          <span
            key={i}
            className="flex items-center gap-1.5 text-xs text-muted-foreground"
          >
            {c.to ? (
              <Button variant="ghost" size="sm" asChild className="h-6 px-1">
                <Link to={c.to} params={c.params as never}>
                  {i === 0 && <ChevronLeft className="h-3 w-3" />} {c.label}
                </Link>
              </Button>
            ) : (
              <span>{c.label}</span>
            )}
            <ChevronRight className="h-3 w-3 opacity-60" />
          </span>
        ))}
        <span className="text-xs font-semibold tracking-tight text-foreground">
          {last.label}
        </span>
      </header>

      {/* This is the scroll container: SidebarInset is `overflow-hidden`, so
          each page owns its own scroll via `min-h-0 flex-1 overflow-y-auto`.
          Without it a form taller than the viewport is clipped and can't
          scroll - invisible on desktop (forms fit) but broken on mobile. */}
      <main className="min-h-0 flex-1 overflow-y-auto">
        <div
          className={cn(
            "edit-page-form mx-auto w-full px-6 py-6",
            // A wide form carries panels and device photos, not just
            // fields - 6xl left a faceplate too small to read.
            wide ? "max-w-[110rem]" : "max-w-2xl",
            className
          )}
        >
          <div className="@container mb-5 flex items-start gap-4">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                <h1 className="text-2xl font-semibold tracking-tight">
                  {title}
                </h1>
                {editing && <EditingNotice id={editing} />}
              </div>
              {subtitle && (
                <p className="mt-1 text-sm text-muted-foreground">{subtitle}</p>
              )}
            </div>
            <div ref={setAside} className="shrink-0 empty:hidden" />
          </div>
          {/* Every form is plan-capable, so the "this will not be written"
              notice belongs to the shell rather than to 139 route files.
              Renders nothing outside plan mode. */}
          <PlanModeBanner />
          <div
            className="contents"
            onKeyDownCapture={hold}
            onInputCapture={hold}
            onPointerDownCapture={hold}
          >
            <AsideContext.Provider value={aside}>
              {children}
            </AsideContext.Provider>
          </div>
        </div>
      </main>
    </div>
  )
}
